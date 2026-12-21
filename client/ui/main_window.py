# client/ui/main_window.py
# Modern Stitch Obsidian-themed main application window for MirrorDroid.
# Features: Fluent TitleBar, Quick Actions Strip, Floating Toolbox, Phone Bezel Viewport,
# Fullscreen HUD, and live telemetry diagnostics.

import logging
import os
import sys
import threading
import time
from typing import Callable, Optional, Tuple, Any

try:
    from PySide6.QtCore import QByteArray, QEvent, QPoint, Qt, QThread, Signal, QTimer, QSize, Slot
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
        QSlider,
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
    def Slot(*types, **kwargs):
        return lambda fn: fn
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
   MirrorDroid · Modern Fluid Obsidian Interface Theme
   ========================================================== */

QMainWindow {
    background-color: #070B12;
    color: #F0F6FC;
    font-family: 'Plus Jakarta Sans', 'Segoe UI', 'Inter', -apple-system, sans-serif;
}

/* --- Top Overlay Menu (Sleek Fluid Capsule Bar) --- */
QFrame#topOverlayMenu {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(9, 14, 24, 0.96), stop:0.5 rgba(14, 22, 38, 0.96), stop:1 rgba(9, 14, 24, 0.96));
    border-bottom: 1px solid rgba(56, 189, 248, 0.22);
    border-bottom-left-radius: 20px;
    border-bottom-right-radius: 20px;
}

QFrame#fluentHeader {
    background-color: transparent;
    border-bottom: 1px solid rgba(148, 163, 184, 0.10);
    min-height: 44px;
    max-height: 44px;
    padding: 0 14px;
}

QPushButton#topPullTab {
    background-color: rgba(12, 18, 32, 0.94);
    border: 1px solid rgba(0, 210, 255, 0.35);
    border-top: none;
    border-bottom-left-radius: 14px;
    border-bottom-right-radius: 14px;
    color: #00d2ff;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 16px;
}

QPushButton#topPullTab:hover {
    background-color: rgba(0, 210, 255, 0.22);
    color: #ffffff;
    border-color: #00f29b;
}

QPushButton#pinOverlayBtn, QPushButton#menuToggleBtn {
    background-color: rgba(255, 255, 255, 0.05);
    border: none;
    border-radius: 12px;
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 600;
    padding: 4px 11px;
    min-height: 24px;
}

QPushButton#pinOverlayBtn:hover, QPushButton#menuToggleBtn:hover {
    background-color: rgba(0, 210, 255, 0.16);
    color: #ffffff;
}

QPushButton#pinOverlayBtn:checked {
    background-color: rgba(0, 210, 255, 0.22);
    color: #00d2ff;
}

/* --- Fluent TitleBar / Header --- */

QLabel#brandIconBox {
    background: transparent;
    border-radius: 8px;
    min-width: 24px;
    max-width: 24px;
    min-height: 24px;
    max-height: 24px;
}

QLabel#brandText {
    color: #ffffff;
    font-size: 14.5px;
    font-weight: 800;
    letter-spacing: -0.2px;
}

QLabel#proBadge {
    background-color: rgba(0, 210, 255, 0.14);
    border: none;
    color: #00d2ff;
    font-size: 9.5px;
    font-weight: 800;
    border-radius: 9px;
    padding: 2px 7px;
    margin-left: 2px;
}

QFrame#deviceChip {
    background-color: rgba(15, 23, 42, 0.78);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 14px;
    padding: 2px 10px;
}

QLabel#deviceChipText {
    color: #f1f5f9;
    font-size: 12px;
    font-weight: 700;
}

QLabel#deviceChipMeta {
    color: #94a3b8;
    font-size: 10px;
    padding-left: 6px;
    border-left: 1px solid rgba(148, 163, 184, 0.18);
}

QLabel#deviceChipBadge {
    background-color: rgba(0, 242, 155, 0.15);
    border: none;
    color: #00f29b;
    font-size: 9.5px;
    font-weight: 800;
    border-radius: 8px;
    padding: 1px 6px;
}

QLabel#telemetryBadgeCyan {
    background-color: rgba(0, 210, 255, 0.10);
    border: none;
    border-radius: 11px;
    color: #38bdf8;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 10px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#telemetryBadgeGreen {
    background-color: rgba(0, 242, 155, 0.12);
    border: none;
    border-radius: 11px;
    color: #00f29b;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 10px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#telemetryBadgeMuted {
    background-color: rgba(148, 163, 184, 0.10);
    border: none;
    border-radius: 11px;
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 600;
    padding: 3px 10px;
}

QPushButton.headerActionBtn {
    background-color: transparent;
    border: none;
    border-radius: 12px;
    color: #cbd5e1;
    font-size: 11.5px;
    font-weight: 600;
    padding: 5px 11px;
    min-height: 24px;
}

QPushButton.headerActionBtn:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: #ffffff;
}

QPushButton.headerActionBtn:pressed {
    background-color: rgba(0, 210, 255, 0.16);
}

/* --- Quick Actions Strip (Fluid Capsule Track, No Boxy Grid) --- */
QFrame#quickActionStrip {
    background-color: transparent;
    border-bottom: none;
    min-height: 42px;
    max-height: 42px;
    padding: 0 12px;
}

QLabel#stripKicker {
    color: #64748b;
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.8px;
    padding-right: 2px;
}

QPushButton.stripBtn {
    background-color: rgba(255, 255, 255, 0.04);
    border: none;
    border-radius: 12px;
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 600;
    padding: 4px 10px;
    min-height: 24px;
}

QPushButton.stripBtn:hover {
    background-color: rgba(255, 255, 255, 0.11);
    color: #ffffff;
}

QPushButton.stripBtn:pressed {
    background-color: rgba(0, 210, 255, 0.18);
    color: #ffffff;
}

QPushButton.stripBtn:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(2, 132, 199, 0.45), stop:1 rgba(0, 180, 216, 0.45));
    color: #38bdf8;
}

QPushButton:disabled {
    color: #64748b;
    background-color: rgba(15, 23, 42, 0.42);
    border: 1px dashed rgba(148, 163, 184, 0.25);
}

QPushButton#navBackBtn {
    color: #38bdf8;
    font-weight: 700;
}
QPushButton#navHomeBtn {
    color: #34d399;
    font-weight: 700;
}
QPushButton#navRecentBtn {
    color: #fbbf24;
    font-weight: 700;
}
QPushButton#ctrlPowerBtn {
    color: #fb7185;
    font-weight: 700;
}
QPushButton#ctrlAudioBtn[active="true"] {
    background-color: rgba(0, 242, 155, 0.14);
    border: none;
    color: #00f29b;
    font-weight: 700;
}

QFrame.vDivider {
    background-color: rgba(148, 163, 184, 0.14);
    min-width: 1px;
    max-width: 1px;
    min-height: 18px;
    max-height: 18px;
    margin: 0 6px;
}

/* --- Workspace & Viewport --- */
QWidget#workspaceViewport {
    background-color: #070B12;
}

QFrame#floatingToolbox, QFrame#rightFloatingToolbox {
    background-color: rgba(11, 17, 30, 0.88);
    border: 1px solid rgba(56, 189, 248, 0.18);
    border-radius: 22px;
    padding: 6px;
    min-width: 44px;
    max-width: 44px;
}

QSlider#rightVolSlider {
    min-height: 85px;
    max-height: 110px;
    min-width: 28px;
    max-width: 28px;
}

QSlider#rightVolSlider::groove:vertical {
    background: #151c2e;
    width: 6px;
    border-radius: 3px;
}

QSlider#rightVolSlider::sub-page:vertical {
    background: #151c2e;
    border-radius: 3px;
}

QSlider#rightVolSlider::add-page:vertical {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #00f29b, stop:1 #00d2ff);
    border-radius: 3px;
}

QSlider#rightVolSlider::handle:vertical {
    background: #00f29b;
    border: 1px solid #ffffff;
    height: 12px;
    width: 12px;
    margin: 0 -3px;
    border-radius: 6px;
}

QSlider#rightVolSlider::handle:vertical:hover {
    background: #ffffff;
    border: 1px solid #00f29b;
}

QPushButton.toolIconBtn {
    background-color: transparent;
    border: none;
    border-radius: 16px;
    color: #94a3b8;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
    font-size: 14px;
}

QPushButton.toolIconBtn:hover {
    background-color: rgba(56, 189, 248, 0.16);
    color: #00d2ff;
}

QPushButton.toolIconBtn:pressed {
    background-color: rgba(0, 210, 255, 0.25);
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

QMessageBox {
    background-color: #161b22;
    color: #e6edf3;
}
QMessageBox QLabel {
    color: #e6edf3;
    font-size: 13px;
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
        self.wait(500)


class AudioConnectWorker(QThread if PYSIDE_AVAILABLE else object):
    """Background worker establishing audio stream handshake with multi-host fallback without blocking GUI."""
    connected = Signal(object, object)
    failed = Signal(str)

    def __init__(self, hosts: Any, port: int = 27185, timeout: float = 3.5, parent=None):
        if PYSIDE_AVAILABLE:
            super().__init__(parent)
        if isinstance(hosts, str):
            self.hosts = [hosts]
        else:
            self.hosts = list(hosts)
        self.port = port
        self.timeout = timeout
        self._stopped = False

    def stop(self):
        self._stopped = True

    def run(self):
        from client.audio import AudioStreamReader
        last_err = None
        for host in self.hosts:
            if self._stopped:
                return
            try:
                reader = AudioStreamReader(host=host, port=self.port)
                handshake = reader.connect_and_read_handshake(timeout=self.timeout)
                if handshake and not self._stopped:
                    logger.info(f"Audio handshake established with {host}:{self.port}")
                    self.connected.emit(reader, handshake)
                    return
            except Exception as e:
                last_err = e
                logger.info(f"Audio probe to {host}:{self.port} unsuccessful ({e}), trying next candidate...")

        if not self._stopped:
            self.failed.emit(f"Could not connect to audio stream on {self.hosts}: {last_err}")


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
        self.right_floating_toolbox: Optional[QFrame] = None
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

    def set_widgets(self, video_widget: VideoWidget, top_overlay: QFrame, floating_toolbox: QFrame, bottom_overlay: Optional[QWidget] = None, right_floating_toolbox: Optional[QFrame] = None):
        self.video_widget = video_widget
        self.top_overlay = top_overlay
        self.floating_toolbox = floating_toolbox
        self.bottom_overlay = bottom_overlay
        self.right_floating_toolbox = right_floating_toolbox

        self.video_widget.setParent(self)
        self.top_overlay.setParent(self)
        self.floating_toolbox.setParent(self)
        if self.right_floating_toolbox:
            self.right_floating_toolbox.setParent(self)
            self.right_floating_toolbox.installEventFilter(self)

        self.top_pull_tab = QPushButton("▼ Menu MirrorDroid (F12)", self)
        self.top_pull_tab.setObjectName("topPullTab")
        self.top_pull_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.top_pull_tab.setToolTip("Buka Overlay Menu (Klik / F12)")
        self.top_pull_tab.clicked.connect(lambda: self.show_top_overlay(manual=True))
        self.top_pull_tab.setVisible(True)
        self.top_overlay.setVisible(False)

        self.fullscreen_exit_btn = QPushButton("✕ Keluar Full (F11)", self)
        self.fullscreen_exit_btn.setObjectName("fullscreenExitBtn")
        self.fullscreen_exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fullscreen_exit_btn.setToolTip("Keluar dari Mode Layar Penuh (F11 / Esc)")
        self.fullscreen_exit_btn.setVisible(False)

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
        is_fs = bool(getattr(self.video_widget, "fullscreen_mode", False))
        if self._top_overlay_visible:
            self.top_overlay.setGeometry(0, 0, w, top_h)
            self.top_overlay.setVisible(True)
            if self.top_pull_tab:
                self.top_pull_tab.setVisible(False)
            if getattr(self, "fullscreen_exit_btn", None):
                self.fullscreen_exit_btn.setVisible(False)
        else:
            self.top_overlay.setGeometry(0, -top_h, w, top_h)
            self.top_overlay.setVisible(False)
            if self.top_pull_tab:
                tab_w = 200
                tab_h = 24
                if is_fs and getattr(self, "fullscreen_exit_btn", None):
                    exit_w = 136
                    total_w = tab_w + 8 + exit_w
                    start_x = (w - total_w) // 2
                    self.top_pull_tab.setGeometry(start_x, 0, tab_w, tab_h)
                    self.top_pull_tab.setVisible(True)
                    self.fullscreen_exit_btn.setGeometry(start_x + tab_w + 8, 1, exit_w, tab_h - 1)
                    self.fullscreen_exit_btn.setVisible(True)
                else:
                    self.top_pull_tab.setGeometry((w - tab_w) // 2, 0, tab_w, tab_h)
                    self.top_pull_tab.setVisible(True)
                    if getattr(self, "fullscreen_exit_btn", None):
                        self.fullscreen_exit_btn.setVisible(False)

        # 3. Floating toolbox on the left
        tb_size = self.floating_toolbox.sizeHint()
        tb_w = max(44, tb_size.width())
        tb_h = max(220, tb_size.height())
        tb_y = (h - tb_h) // 2
        if self._top_overlay_visible and self._top_overlay_pinned:
            tb_y = max(top_h + 10, tb_y)
        self.floating_toolbox.setGeometry(14, tb_y, tb_w, tb_h)

        # 3b. Floating toolbox on the right (Volume, Slider, Rotate, Power, Screen Off)
        if self.right_floating_toolbox:
            rtb_size = self.right_floating_toolbox.sizeHint()
            rtb_w = max(44, rtb_size.width())
            rtb_h = max(260, rtb_size.height())
            rtb_y = (h - rtb_h) // 2
            if self._top_overlay_visible and self._top_overlay_pinned:
                rtb_y = max(top_h + 10, rtb_y)
            self.right_floating_toolbox.setGeometry(w - rtb_w - 14, rtb_y, rtb_w, rtb_h)
            self.right_floating_toolbox.setVisible(True)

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
        if self.right_floating_toolbox:
            self.right_floating_toolbox.raise_()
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
    switch_device_success = Signal(object)
    switch_device_failed = Signal(str, str)
    dual_screen_ready = Signal(object)
    dual_screen_failed = Signal(str, str)

    def __init__(self, handshake: VideoHandshake, reader: VideoStreamReader,
                 controller=None, audio_reader=None, audio_handshake=None,
                 reconnect_callback: Optional[Callable] = None,
                 usb_repair_callback: Optional[Callable] = None,
                 device_probe_callback: Optional[Callable[[], bool]] = None,
                 max_reconnect_attempts: int = 0,
                 serial: Optional[str] = None,
                 adb: Optional[Any] = None,
                 on_switch_to_remote_pc: Optional[Callable[[], None]] = None,
                 embedded_in_workspace: bool = False,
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
        self.on_switch_to_remote_pc = on_switch_to_remote_pc
        self._embedded_in_workspace = embedded_in_workspace
        self.audio_thread = None
        self.audio_player = None
        self.decoder = H264Decoder()

        self.reconnect_callback = reconnect_callback
        self.usb_repair_callback = usb_repair_callback
        self.device_probe_callback = device_probe_callback
        self.max_reconnect_attempts = max_reconnect_attempts
        self.settings_manager = SettingsManager()
        self.audio_port = getattr(audio_reader, 'port', None)
        self._audio_expected = audio_reader is not None
        self._audio_output_mode = "only_phone" if self.settings_manager.current.audio_muted else (
            "both" if self.settings_manager.current.audio_dup else "only_laptop"
        )
        self._reconnecting = False
        self._stream_dead = False
        self._closing = False
        self._usb_fault = False
        self._usb_repairing = False
        self._link_probe_running = False
        self._recording = False
        self._recorder = None
        self._device_name = handshake.device_name
        self._fps_badge_live: Optional[bool] = None

        self.reconnect_status.connect(self._on_reconnect_status)
        self.reconnect_finished.connect(self._on_reconnect_finished)
        self.usb_repair_finished.connect(self._on_usb_repair_finished)
        self.link_probe_finished.connect(self._on_link_probe_finished)
        self.switch_device_success.connect(self._on_switch_device_success)
        self.switch_device_failed.connect(self._on_switch_device_failed)
        self.dual_screen_ready.connect(self._on_dual_screen_ready)
        self.dual_screen_failed.connect(self._on_dual_screen_failed)

        self.setStyleSheet(STITCH_THEME_STYLE)
        if self._embedded_in_workspace:
            self.setWindowFlags(Qt.WindowType.Widget)
        else:
            self.setWindowTitle(f"MirrorDroid Ultra · {handshake.device_name}")
        self.setMinimumSize(720, 520)

        screen_geo = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        screen_h = screen_geo.height() if screen_geo else 900
        screen_w = screen_geo.width() if screen_geo else 1600
        if handshake.height > handshake.width:
            # Portrait: use full available height without artificial 860px cap
            initial_h = max(560, screen_h - 60)
            initial_w = max(460, min(screen_w - 80, int(initial_h * (handshake.width / max(1, handshake.height))) + 120))
        else:
            initial_w = min(1440, max(720, screen_w - 80))
            initial_h = min(900, max(520, screen_h - 80))

        if self.settings_manager.current.always_on_top and not self._embedded_in_workspace:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._was_maximized_before_fullscreen = False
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
        self._apply_dev_mode_feature_gates()

        try:
            from client.session import register_window
            register_window(self)
        except Exception:
            pass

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
        self.setAcceptDrops(True)
        self.telemetry_timer.start(1000)

    def _init_ui(self):
        """Constructs the complete Stitch-compliant application interface with Overlay Architecture."""
        # 1. Base Video Widget
        self.video_widget = VideoWidget()
        self.video_widget.setAcceptDrops(True)
        self.video_widget.set_device_dimensions(self.handshake.width, self.handshake.height)
        s = self.settings_manager.current
        self.video_widget.settings_manager = self.settings_manager
        self.video_widget.joystick_opacity = s.joystick_opacity
        self.video_widget.button_radius_scale = getattr(s, 'button_radius_scale', 1.0)
        self.video_widget.extra_keys_enabled = s.extra_keys_enabled
        self.video_widget.load_keymap_profile(s.joystick_profile, self.settings_manager)
        if s.game_mode:
            self.video_widget.set_game_mode(True)
        self.video_widget.joystick_repositioned.connect(self._on_joystick_repositioned)
        self.video_widget.keymapper_mode_changed.connect(self._on_keymapper_mode_changed)
        self.video_widget.keymap_saved.connect(self._on_keymap_saved)
        self.video_widget.fullscreen_toggle_requested.connect(self._toggle_fullscreen)
        if self.controller:
            self.video_widget.control_manager = self.controller
            if hasattr(self.controller, 'device_rotated_signal'):
                self.controller.device_rotated_signal.connect(self._on_device_rotated)
            if hasattr(self.controller, 'clipboard_received_signal'):
                self.controller.clipboard_received_signal.connect(self._on_clipboard_synced)
            if hasattr(self.controller, 'screen_power_state_signal'):
                self.controller.screen_power_state_signal.connect(self._on_device_screen_power_state)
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

        # Compact banner shown only in developer-mode-free APK mirroring mode
        self.no_dev_banner = QLabel(
            "⚠ Mode Tanpa Dev — Fitur yang dikunci tidak bisa diklik. "
            "Untuk memakai fitur ini, sambungkan dengan Dev Mode."
        )
        self.no_dev_banner.setObjectName("noDevNoticeBanner")
        self.no_dev_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_dev_banner.setStyleSheet(
            "QLabel#noDevNoticeBanner { background-color: rgba(245, 158, 11, 0.14); "
            "color: #fcd34d; border-bottom: 1px solid rgba(245, 158, 11, 0.28); "
            "padding: 3px 10px; font-size: 11px; font-weight: 600; }"
        )
        self.no_dev_banner.setVisible(False)
        to_layout.addWidget(self.no_dev_banner)

        # 3. Left Floating Toolbox
        self.floating_toolbox = self._build_floating_toolbox()

        # 3b. Right Floating Toolbox (Volume, Slider, Rotate, Power, Screen Off)
        self.right_floating_toolbox = self._build_right_floating_toolbox()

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
            right_floating_toolbox=self.right_floating_toolbox,
        )
        if getattr(self.overlay_container, "fullscreen_exit_btn", None):
            self.overlay_container.fullscreen_exit_btn.clicked.connect(self._toggle_fullscreen)
        self.setCentralWidget(self.overlay_container)

        self._setup_shortcuts()
        self._apply_dev_mode_feature_gates()

    @property
    def _is_apk_no_dev_mode(self) -> bool:
        return self.serial is None and getattr(self.reader, "host", "") not in ("", "127.0.0.1", "localhost", "demo")

    def _apply_dev_mode_feature_gates(self):
        """Disables controls requiring ADB / Dev Mode when connected via no-dev APK mode."""
        dev_tip = "Untuk memakai fitur ini, sambungkan dengan Dev Mode."
        no_dev = self._is_apk_no_dev_mode
        if hasattr(self, "no_dev_banner") and self.no_dev_banner is not None:
            self.no_dev_banner.setVisible(no_dev)

        gated = [
            (getattr(self, "mute_btn", None), "🎧 Audio (Dev Mode)"),
            (getattr(self, "screen_off_btn", None), "🌙 Layar Off (Dev Mode)"),
            (getattr(self, "rotate_btn", None), "⟳ Putar (Dev Mode)"),
            (getattr(self, "right_screen_off_btn", None), None),
            (getattr(self, "right_rotate_btn", None), None),
            (getattr(self, "apk_btn", None), None),
        ]
        if no_dev:
            for btn, locked_label in gated:
                if btn is None:
                    continue
                btn.setEnabled(False)
                btn.setToolTip(dev_tip)
                if locked_label is not None:
                    btn.setText(locked_label)
            if hasattr(self, "mute_btn") and self.mute_btn is not None:
                self.mute_btn.setProperty("active", "false")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)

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
        icon_path = ""
        for cand in [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets", "icon.png"),
            os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "icon.png"),
            os.path.join(os.path.dirname(sys.executable), "assets", "icon.png"),
            os.path.join(os.path.dirname(sys.executable), "_internal", "assets", "icon.png"),
        ]:
            if cand and os.path.exists(cand):
                icon_path = cand
                break
        if icon_path:
            pix = QPixmap(icon_path).scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            icon_box.setPixmap(pix)
        else:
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
        self.device_chip_label.setToolTip(self._device_name)
        self.device_label = self.device_chip_label
        chip_layout.addWidget(self.device_chip_label)

        is_apk_wifi = self.serial is None and getattr(self.reader, "host", "") not in ("", "127.0.0.1", "localhost", "demo")
        conn_type = "Wi-Fi APK" if is_apk_wifi else ("Wi-Fi 5GHz" if self.serial and ":" in str(self.serial) else "USB Cable")
        self.device_conn_label = QLabel(conn_type)
        self.device_conn_label.setObjectName("deviceChipMeta")
        chip_layout.addWidget(self.device_conn_label)

        conn_badge = "APK" if is_apk_wifi else ("LAN" if self.serial and ":" in str(self.serial) else "USB")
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

        # Mode Switcher positioned inside header right-side action zone (replaces redundant outer bar)
        mode_wrap = QFrame()
        mode_wrap.setStyleSheet(
            "QFrame { background: rgba(9, 14, 25, 0.90); border: 1px solid rgba(56, 189, 248, 0.20); border-radius: 12px; }"
        )
        mw_layout = QHBoxLayout(mode_wrap)
        mw_layout.setContentsMargins(3, 3, 3, 3)
        mw_layout.setSpacing(4)

        self.screen_hp_btn = QPushButton("● Screen HP")
        self.screen_hp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.screen_hp_btn.setCheckable(True)
        self.screen_hp_btn.setChecked(True)
        self.screen_hp_btn.setToolTip("Mode aktif saat ini: Tampilan Layar HP")
        self.screen_hp_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #94A3B8; border: none; border-radius: 9px; padding: 4px 11px; font-size: 11px; font-weight: 700; }"
            "QPushButton:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #00B4D8); color: #FFFFFF; }"
            "QPushButton:hover:!checked { background: rgba(255,255,255,0.08); color: #FFFFFF; }"
        )
        self.screen_hp_btn.clicked.connect(lambda: self.screen_hp_btn.setChecked(True))

        self.screen_laptop_btn = QPushButton("◈ Screen Laptop")
        self.screen_laptop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.screen_laptop_btn.setCheckable(True)
        self.screen_laptop_btn.setChecked(False)
        self.screen_laptop_btn.setToolTip("Beralih ke Menu Screen Laptop (Remote PC) di jendela yang sama")
        self.screen_laptop_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #94A3B8; border: none; border-radius: 9px; padding: 4px 11px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.10); color: #FFFFFF; }"
        )
        self.screen_laptop_btn.clicked.connect(self._on_switch_to_laptop_clicked)

        mw_layout.addWidget(self.screen_hp_btn)
        mw_layout.addWidget(self.screen_laptop_btn)
        h_layout.addWidget(mode_wrap)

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
        s_layout.setContentsMargins(8, 0, 8, 0)
        s_layout.setSpacing(4)

        # 1. Navigation Cluster
        kicker = QLabel("NAV")
        kicker.setObjectName("stripKicker")
        s_layout.addWidget(kicker)

        self.back_btn = QPushButton("◀ Back")
        self.back_btn.setObjectName("navBackBtn")
        self.back_btn.setProperty("class", "stripBtn")
        self.back_btn.setToolTip("Android Back (Esc / Right-Click)")
        self.back_btn.clicked.connect(self._on_back_clicked)
        s_layout.addWidget(self.back_btn)

        self.home_btn = QPushButton("● Home")
        self.home_btn.setObjectName("navHomeBtn")
        self.home_btn.setProperty("class", "stripBtn")
        self.home_btn.setToolTip("Android Home (Middle-Click)")
        self.home_btn.clicked.connect(self._on_home_clicked)
        s_layout.addWidget(self.home_btn)

        self.app_switch_btn = QPushButton("■ Recent")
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
        self.rotate_btn = QPushButton("⟳ Putar")
        self.rotate_btn.setProperty("class", "stripBtn")
        self.rotate_btn.setCheckable(True)
        self.rotate_btn.setToolTip("Putar Layar Ponsel (Rotate)")
        self.rotate_btn.clicked.connect(self._on_rotate_clicked)
        s_layout.addWidget(self.rotate_btn)

        power_btn = QPushButton("⚡ Power")
        power_btn.setObjectName("ctrlPowerBtn")
        power_btn.setProperty("class", "stripBtn")
        power_btn.setToolTip("Kunci / Bangunkan Layar Ponsel")
        power_btn.clicked.connect(self._on_power_clicked)
        s_layout.addWidget(power_btn)

        vol_down_btn = QPushButton("🔉")
        vol_down_btn.setProperty("class", "stripBtn")
        vol_down_btn.setToolTip("Volume Down")
        vol_down_btn.clicked.connect(self._on_vol_down_clicked)
        s_layout.addWidget(vol_down_btn)

        vol_up_btn = QPushButton("🔊")
        vol_up_btn.setProperty("class", "stripBtn")
        vol_up_btn.setToolTip("Volume Up")
        vol_up_btn.clicked.connect(self._on_vol_up_clicked)
        s_layout.addWidget(vol_up_btn)

        self.mute_btn = QPushButton("🎧 Only Laptop ▾")
        self.mute_btn.setObjectName("ctrlAudioBtn")
        self.mute_btn.setProperty("class", "stripBtn")
        self.mute_btn.setProperty("active", "true")
        self.mute_btn.setToolTip("Klik / Klik Kanan: Opsi Audio & Mute (Only Laptop / Only Phone / Keduanya)")
        self.mute_btn.clicked.connect(self._open_audio_menu_from_button)
        self.mute_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.mute_btn.customContextMenuRequested.connect(self._show_audio_context_menu)
        s_layout.addWidget(self.mute_btn)

        self.screen_off_btn = QPushButton("🌙 Layar Off")
        self.screen_off_btn.setProperty("class", "stripBtn")
        self.screen_off_btn.setCheckable(True)
        self.screen_off_btn.setToolTip("Matikan LCD Fisik Ponsel saat Mirroring")
        self.screen_off_btn.clicked.connect(self._toggle_screen_power)
        s_layout.addWidget(self.screen_off_btn)

        # Divider
        div2 = QFrame()
        div2.setProperty("class", "vDivider")
        s_layout.addWidget(div2)

        # 3. Utilities Cluster
        s = self.settings_manager.current
        self.game_mode_btn = QPushButton("🎮 Game")
        self.game_mode_btn.setProperty("class", "stripBtn")
        self.game_mode_btn.setCheckable(True)
        self.game_mode_btn.setChecked(s.game_mode)
        self.game_mode_btn.setToolTip("Toggle Mode Game WASD (F10)")
        self.game_mode_btn.clicked.connect(self._toggle_game_mode)
        s_layout.addWidget(self.game_mode_btn)

        self.edit_keymap_btn = QPushButton("🎯 Atur Tombol")
        self.edit_keymap_btn.setObjectName("editKeymapBtn")
        self.edit_keymap_btn.setProperty("class", "stripBtn")
        self.edit_keymap_btn.setCheckable(True)
        self.edit_keymap_btn.setChecked(False)
        self.edit_keymap_btn.setToolTip("Atur Tata Letak Tombol Langsung di Layar Game (Visual Keymapper)")
        self.edit_keymap_btn.clicked.connect(self._toggle_on_screen_keymapper)
        s_layout.addWidget(self.edit_keymap_btn)

        self.game_settings_btn = QPushButton("⚙ Opsi")
        self.game_settings_btn.setProperty("class", "stripBtn")
        self.game_settings_btn.setToolTip("Buka Studio Pengaturan Opasitas & Preset Game")
        self.game_settings_btn.clicked.connect(self._open_game_controls_dialog)
        s_layout.addWidget(self.game_settings_btn)

        clip_btn = QPushButton("📋 Clip")
        clip_btn.setProperty("class", "stripBtn")
        clip_btn.setToolTip("Sinkronisasi Clipboard Ponsel")
        clip_btn.clicked.connect(lambda: self._on_clipboard_synced("Synced"))
        s_layout.addWidget(clip_btn)

        self.scale_mode_btn = QPushButton("⛶ Rasio")
        self.scale_mode_btn.setObjectName("scaleModeBtn")
        self.scale_mode_btn.setProperty("class", "stripBtn")
        self.scale_mode_btn.setToolTip("Ganti Mode Tampilan: Rasio Asli (1:1) / Penuhi Layar")
        self.scale_mode_btn.clicked.connect(self._cycle_scale_mode)
        s_layout.addWidget(self.scale_mode_btn)

        self.fullscreen_btn = QPushButton("⛶ Full")
        self.fullscreen_btn.setObjectName("stripFullscreenBtn")
        self.fullscreen_btn.setProperty("class", "stripBtn")
        self.fullscreen_btn.setCheckable(True)
        self.fullscreen_btn.setToolTip("Layar Penuh (F11 / Esc)")
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        s_layout.addWidget(self.fullscreen_btn)

        self.status_toggle_btn = QPushButton("📊 Status")
        self.status_toggle_btn.setObjectName("statusToggleBtn")
        self.status_toggle_btn.setProperty("class", "stripBtn")
        self.status_toggle_btn.setCheckable(True)
        self.status_toggle_btn.setChecked(False)
        self.status_toggle_btn.setToolTip("Toggle Status Bar Bawah (F9)")
        self.status_toggle_btn.clicked.connect(self._toggle_status_bar_overlay)
        s_layout.addWidget(self.status_toggle_btn)

        s_layout.addStretch(1)

        self.menu_toggle_btn = QPushButton("▲ Tutup")
        self.menu_toggle_btn.setObjectName("menuToggleBtn")
        self.menu_toggle_btn.setProperty("class", "stripBtn")
        self.menu_toggle_btn.setToolTip("Sembunyikan Overlay Menu ini (F12)")
        self.menu_toggle_btn.clicked.connect(self._toggle_top_overlay)
        s_layout.addWidget(self.menu_toggle_btn)

        self.pin_overlay_btn = QPushButton("📌")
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
        self.record_btn.setToolTip("Mulai / Berhenti Rekam Layar (Disimpan di Videos/MirrorDroid, Klik Kanan untuk Buka Folder)")
        self.record_btn.clicked.connect(self._toggle_recording)
        self.record_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.record_btn.customContextMenuRequested.connect(self._open_recordings_folder)
        tb_col.addWidget(self.record_btn)

        # Tool 3: Install APK / Push File
        self.apk_btn = QPushButton("📁")
        self.apk_btn.setProperty("class", "toolIconBtn")
        self.apk_btn.setToolTip("Install APK / Push File to Phone")
        self.apk_btn.clicked.connect(self._install_apk)
        tb_col.addWidget(self.apk_btn)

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

    def _build_right_floating_toolbox(self) -> QFrame:
        """
        Builds the sleek Right Floating Tool Panel (Toolbox Kanan):
        Contains vertical volume slider, Vol Up/Down, Screen Rotate, Screen Off, Power, and Game Mode toggle.
        Eliminates the empty right space while offering instant one-click device interactions.
        """
        tb = QFrame()
        tb.setObjectName("rightFloatingToolbox")
        tb_col = QVBoxLayout(tb)
        tb_col.setContentsMargins(4, 8, 4, 8)
        tb_col.setSpacing(6)
        tb_col.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # Tool 1: Volume Up
        vol_up_btn = QPushButton("🔊")
        vol_up_btn.setProperty("class", "toolIconBtn")
        vol_up_btn.setToolTip("Volume Up (+5%)")
        vol_up_btn.clicked.connect(self._on_vol_up_clicked)
        tb_col.addWidget(vol_up_btn)

        # Tool 2: Vertical Volume Slider
        self.right_vol_slider = QSlider(Qt.Orientation.Vertical)
        self.right_vol_slider.setObjectName("rightVolSlider")
        self.right_vol_slider.setRange(0, 100)
        current_vol = 100
        if hasattr(self, 'settings_manager'):
            current_vol = int(self.settings_manager.current.audio_volume * 100)
        self.right_vol_slider.setValue(current_vol)
        self.right_vol_slider.setToolTip(f"Volume: {current_vol}%")
        self.right_vol_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.right_vol_slider.valueChanged.connect(self._on_right_vol_slider_changed)
        tb_col.addWidget(self.right_vol_slider, 0, Qt.AlignmentFlag.AlignHCenter)

        # Tool 3: Volume Down
        vol_down_btn = QPushButton("🔉")
        vol_down_btn.setProperty("class", "toolIconBtn")
        vol_down_btn.setToolTip("Volume Down (-5%)")
        vol_down_btn.clicked.connect(self._on_vol_down_clicked)
        tb_col.addWidget(vol_down_btn)

        tb_col.addSpacing(4)
        div = QFrame()
        div.setStyleSheet("background-color: #21293e; min-height: 1px; max-height: 1px;")
        tb_col.addWidget(div)
        tb_col.addSpacing(4)

        # Tool 4: Rotate Screen
        self.right_rotate_btn = QPushButton("⟳")
        self.right_rotate_btn.setProperty("class", "toolIconBtn")
        self.right_rotate_btn.setToolTip("Rotate Device Screen (Portrait / Landscape)")
        self.right_rotate_btn.clicked.connect(self._on_rotate_clicked)
        tb_col.addWidget(self.right_rotate_btn)

        # Tool 5: Screen Off / Sleep
        self.right_screen_off_btn = QPushButton("🌙")
        self.right_screen_off_btn.setProperty("class", "toolIconBtn")
        self.right_screen_off_btn.setCheckable(True)
        self.right_screen_off_btn.setToolTip("Matikan / Nyalakan LCD Fisik Ponsel")
        self.right_screen_off_btn.clicked.connect(self._toggle_screen_power)
        tb_col.addWidget(self.right_screen_off_btn)

        # Tool 6: Power Key
        pwr_btn = QPushButton("⚡")
        pwr_btn.setProperty("class", "toolIconBtn")
        pwr_btn.setToolTip("Power Button (Wake / Lock phone)")
        pwr_btn.clicked.connect(self._on_power_clicked)
        tb_col.addWidget(pwr_btn)

        # Tool 7: Game Mode WASD & Overlay
        self.right_game_btn = QPushButton("🎮")
        self.right_game_btn.setProperty("class", "toolIconBtn")
        self.right_game_btn.setCheckable(True)
        s = self.settings_manager.current if hasattr(self, 'settings_manager') else None
        if s and s.game_mode:
            self.right_game_btn.setChecked(True)
        self.right_game_btn.setToolTip("Game Mode WASD Joystick & Keymapper (F10)")
        self.right_game_btn.clicked.connect(self._toggle_game_mode)
        tb_col.addWidget(self.right_game_btn)

        return tb

    def _on_right_vol_slider_changed(self, value: int):
        vol_float = max(0.0, min(1.0, value / 100.0))
        if hasattr(self, 'right_vol_slider'):
            self.right_vol_slider.setToolTip(f"Volume: {value}%")
        if getattr(self, 'audio_player', None):
            self.audio_player.set_volume(vol_float)
        if hasattr(self, 'settings_manager'):
            self.settings_manager.current.audio_volume = vol_float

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
            act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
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

    def _open_recordings_folder(self, pos=None):
        """Opens the Videos/MirrorDroid folder in Windows File Explorer."""
        try:
            from client.recorder import get_default_record_dir
            folder = get_default_record_dir()
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            logger.warning(f"Could not open recordings directory: {e}")

    def _toggle_recording(self):
        """Toggles screen and audio MP4 recording into Videos/MirrorDroid/."""
        if not self._recording:
            try:
                from client.recorder import ScreenRecorder, PYAV_AVAILABLE
                if not PYAV_AVAILABLE:
                    QMessageBox.warning(self, "Perekaman Tidak Tersedia", "Library PyAV (av) diperlukan untuk merekam layar.")
                    return

                w = getattr(self.handshake, 'width', 1080)
                h = getattr(self.handshake, 'height', 1920)
                fps = getattr(self.handshake, 'max_fps', 60) or 60
                has_audio = bool(self.audio_thread and self.audio_reader)
                sample_rate = getattr(self.audio_handshake, 'sample_rate', 48000) if has_audio else 48000
                channels = getattr(self.audio_handshake, 'channels', 2) if has_audio else 2

                self._recorder = ScreenRecorder(
                    width=w,
                    height=h,
                    fps=fps,
                    sample_rate=sample_rate,
                    channels=channels,
                    include_audio=has_audio
                )
                self._recorder.start()
                self._recording = True
                self.record_btn.setStyleSheet("color: #ffffff; background-color: #f43f5e; border-radius: 6px; font-weight: bold;")
                self.record_btn.setToolTip("Berhenti Rekam Layar (Sedang Merekam)")
                rel_name = os.path.basename(self._recorder.filepath)
                self.status_bar.showMessage(f"⏺ Merekam: Videos/MirrorDroid/{rel_name}", 5000)
                logger.info(f"Screen recording started -> {self._recorder.filepath}")
            except Exception as e:
                logger.error(f"Failed to start screen recorder: {e}", exc_info=True)
                self.status_bar.showMessage(f"Gagal merekam: {e}", 5000)
                self._recording = False
                self._recorder = None
        else:
            self._recording = False
            self.record_btn.setStyleSheet("")
            self.record_btn.setToolTip("Mulai / Berhenti Rekam Layar (Disimpan di Videos/MirrorDroid, Klik Kanan untuk Buka Folder)")
            if self._recorder:
                try:
                    out_path = self._recorder.stop()
                    rel_name = os.path.basename(out_path)
                    self.status_bar.showMessage(f"⏹ Tersimpan: Videos/MirrorDroid/{rel_name}", 8000)
                    logger.info(f"Screen recording saved -> {out_path}")
                except Exception as e:
                    logger.error(f"Failed to finalize screen recording: {e}", exc_info=True)
                    self.status_bar.showMessage(f"Gagal menyimpan rekaman: {e}", 5000)
                finally:
                    self._recorder = None

    def dragEnterEvent(self, event):
        """Accept file drag events for drag-and-drop APK installation or file pushing."""
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        """Handles dropped files: installs APKs or pushes media/documents to phone storage."""
        if not event.mimeData() or not event.mimeData().hasUrls():
            event.ignore()
            return
        event.acceptProposedAction()
        urls = event.mimeData().urls()
        file_paths = [u.toLocalFile() for u in urls if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
        if not file_paths:
            return
        if not self.adb or not self.serial:
            msg = (
                "Untuk memakai fitur ini, sambungkan dengan Dev Mode."
                if self._is_apk_no_dev_mode
                else "No ADB device connected to receive dropped files."
            )
            self.status_bar.showMessage(msg, 5000)
            QMessageBox.information(self, "Butuh Dev Mode", msg) if self._is_apk_no_dev_mode else QMessageBox.warning(self, "No Device", msg)
            return

        def _handle_dropped_files():
            for fpath in file_paths:
                fname = os.path.basename(fpath)
                ext = os.path.splitext(fname)[1].lower()
                if ext == ".apk":
                    QTimer.singleShot(0, lambda fn=fname: self.status_bar.showMessage(f"📦 Menginstal APK: {fn}...", 0))
                    try:
                        res = self.adb._run_adb(["-s", self.serial, "install", "-r", fpath], timeout=120)
                        msg = f"✅ Berhasil menginstal {fname}!" if "Success" in res else f"Install output: {res[:60]}"
                        QTimer.singleShot(0, lambda m=msg: self.status_bar.showMessage(m, 6000))
                    except Exception as err:
                        QTimer.singleShot(0, lambda fn=fname, e=err: self.status_bar.showMessage(f"❌ Gagal instal {fn}: {e}", 6000))
                else:
                    target_dir = "/sdcard/Download/"
                    QTimer.singleShot(0, lambda fn=fname: self.status_bar.showMessage(f"📤 Mengirim {fn} ke {target_dir}...", 0))
                    try:
                        self.adb.push_file(self.serial, fpath, target_dir + fname)
                        try:
                            self.adb.shell(self.serial, f"am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://{target_dir}{fname}")
                        except Exception:
                            pass
                        QTimer.singleShot(0, lambda fn=fname: self.status_bar.showMessage(f"✅ Berhasil mengirim {fn} ke HP!", 6000))
                    except Exception as err:
                        QTimer.singleShot(0, lambda fn=fname, e=err: self.status_bar.showMessage(f"❌ Gagal kirim {fn}: {e}", 6000))

        threading.Thread(target=_handle_dropped_files, daemon=True).start()

    def _install_apk(self):
        """Opens file dialog to select and install an APK via ADB."""
        path, _ = QFileDialog.getOpenFileName(self, "Install APK / Push File to Device", "", "Android Package (*.apk);;All Files (*.*)")
        if not path:
            return
        if not self.adb or not self.serial:
            msg = (
                "Untuk memakai fitur ini, sambungkan dengan Dev Mode."
                if self._is_apk_no_dev_mode
                else "No ADB device connected to install APK."
            )
            self.status_bar.showMessage(msg, 5000)
            QMessageBox.information(self, "Butuh Dev Mode", msg) if self._is_apk_no_dev_mode else QMessageBox.warning(self, "No Device", msg)
            return
        self.status_bar.showMessage(f"Installing {os.path.basename(path)}...", 0)
        def _worker():
            try:
                res = self.adb._run_adb(["-s", self.serial, "install", "-r", path], timeout=60)
                msg = f"Installed {os.path.basename(path)} successfully!" if "Success" in res else f"Install output: {res[:50]}"
                QTimer.singleShot(0, lambda m=msg: self.status_bar.showMessage(m, 5000))
            except Exception as e:
                QTimer.singleShot(0, lambda err=e: self.status_bar.showMessage(f"Install failed: {err}", 5000))
        threading.Thread(target=_worker, daemon=True).start()

    def _expand_notifications(self):
        """Pulls down the Android notification shade via ADB or Accessibility Service."""
        if self.adb and self.serial:
            try:
                threading.Thread(
                    target=lambda: self.adb._run_adb(["-s", self.serial, "shell", "cmd", "statusbar", "expand-notifications"]),
                    daemon=True
                ).start()
                self.status_bar.showMessage("Notifications pulled down", 2000)
            except Exception as e:
                logger.error(f"Failed to expand notifications: {e}")
        elif self.controller and self.controller.sender:
            try:
                self.controller.sender.expand_notification_panel()
                self.status_bar.showMessage("Panel notifikasi dibuka", 2000)
            except Exception as e:
                logger.error(f"Failed to expand notifications via APK control: {e}")

    def _open_device_picker(self):
        """Opens the Device Connection Manager for switching devices or launching dual screens."""
        if hasattr(self, 'adb') and self.adb:
            from client.ui.device_picker import DevicePicker
            picker = DevicePicker(self.adb, parent=self, current_serial=self.serial)
            if picker.exec() == DevicePicker.DialogCode.Accepted:
                if picker.is_dual_screen_requested:
                    target = picker.selected_device
                    if not target or target.serial == self.serial:
                        for d in getattr(picker, 'all_ready_devices', []):
                            if d.serial != self.serial:
                                target = d
                                break
                    if target and target.serial != self.serial:
                        self._launch_dual_screen(target.serial)
                    else:
                        self.status_bar.showMessage("Tidak ada perangkat lain yang terdeteksi untuk Dual Screen.", 4000)
                elif picker.is_open_all_requested:
                    ready = getattr(picker, 'all_ready_devices', [])
                    if not self.serial and ready:
                        first_dev = ready[0]
                        self._switch_device(first_dev.serial)
                        for dev in ready[1:]:
                            self._launch_dual_screen(dev.serial)
                    else:
                        for dev in ready:
                            if dev.serial != self.serial:
                                self._launch_dual_screen(dev.serial)
                elif picker.selected_device:
                    if picker.selected_device.serial == self.serial:
                        self.status_bar.showMessage(f"Device {self.serial} sudah aktif di layar ini.", 3000)
                    else:
                        self._switch_device(picker.selected_device.serial)

    def _switch_device(self, new_serial: str):
        """Seamlessly switches the current window to another connected Android device without freezing GUI."""
        logger.info(f"Switching device from {self.serial} to {new_serial}...")
        self.status_bar.showMessage(f"Sedang beralih ke {new_serial}...", 0)
        if hasattr(self, 'video_widget') and hasattr(self.video_widget, 'show_connecting'):
            self.video_widget.show_connecting("Beralih Device...", f"Menghubungkan ke {new_serial}")

        # Finalize screen recorder if recording
        if getattr(self, '_recording', False) and getattr(self, '_recorder', None):
            try:
                self._recorder.stop()
                self._recorder = None
                self._recording = False
                self.record_btn.setStyleSheet("")
            except Exception:
                pass

        if getattr(self, '_screen_power_off', False):
            self._sync_adb_screen_power(2)
            self._screen_power_off = False

        # Snapshot old resources to tear down in background worker (never block Qt GUI thread)
        old_video_thread = getattr(self, 'video_thread', None)
        old_decoder = getattr(self, 'decoder', None)
        old_reader = getattr(self, 'reader', None)
        old_controller = getattr(self, 'controller', None)
        old_audio_thread = getattr(self, 'audio_thread', None)
        old_audio_player = getattr(self, 'audio_player', None)
        old_audio_reader = getattr(self, 'audio_reader', None)
        old_audio_worker = getattr(self, '_audio_worker', None)
        old_serial = self.serial

        # Disconnect old video signals immediately from GUI callbacks
        if old_video_thread:
            try:
                old_video_thread.frame_ready.disconnect()
            except Exception:
                pass
            try:
                old_video_thread.connection_lost.disconnect()
            except Exception:
                pass

        # Close old audio player cleanly on the GUI thread (QAudioSink thread affinity)
        if old_audio_player:
            try:
                old_audio_player.close()
            except Exception:
                pass

        # Unlink immediately from main window state
        self.video_thread = None
        self.decoder = None
        self.reader = None
        self.controller = None
        self.audio_thread = None
        self.audio_player = None
        self.audio_reader = None
        self._audio_worker = None
        self._audio_connecting = False
        self._stream_dead = False
        self._reconnecting = False

        # Detach cleanup of old resources into a background thread so new device connection starts immediately
        def cleanup_old_resources():
            try:
                if old_audio_worker:
                    try:
                        old_audio_worker.stop()
                        if hasattr(old_audio_worker, 'wait'):
                            old_audio_worker.wait(400)
                    except Exception:
                        pass
                if old_audio_thread:
                    try:
                        old_audio_thread.stop()
                    except Exception:
                        pass
                if old_audio_reader:
                    try:
                        old_audio_reader.close()
                    except Exception:
                        pass
                if old_video_thread:
                    try:
                        old_video_thread.stop()
                    except Exception:
                        pass
                if old_decoder:
                    try:
                        old_decoder.close()
                    except Exception:
                        pass
                if old_reader:
                    try:
                        old_reader.close()
                    except Exception:
                        pass
                if old_controller:
                    try:
                        old_controller.close()
                    except Exception:
                        pass
                if old_serial and self.adb and old_serial != new_serial:
                    try:
                        # Only remove socket forwards for the retired transport.
                        # Do NOT kill the server process here because if old_serial (e.g. Wi-Fi)
                        # and new_serial (e.g. USB) are the same physical phone, killing it
                        # asynchronously here would destroy the newly starting session.
                        self.adb.remove_all_forwards(old_serial)
                        self.adb.stop_local_shell(old_serial)
                    except Exception:
                        pass
            except Exception:
                pass

        threading.Thread(target=cleanup_old_resources, daemon=True).start()

        def worker():
            try:
                # 1. Ensure target device is awake so encoder outputs frames immediately
                if self.adb:
                    try:
                        self.adb.ensure_device_awake(new_serial)
                    except Exception:
                        pass

                # 2. Start session for target device
                from client.session import start_device_session
                s = self.settings_manager.current
                res = start_device_session(
                    serial=new_serial,
                    adb=self.adb,
                    max_size=s.max_size,
                    bit_rate=s.bit_rate,
                    max_fps=s.max_fps,
                    no_control=False,
                    audio_enabled=s.audio_enabled,
                    audio_dup=s.audio_dup,
                    audio_source=s.audio_source,
                    timeout=14.0
                )
                self.switch_device_success.emit(res)
            except Exception as e:
                err_msg = str(e)
                logger.error(f"Failed to switch to {new_serial}: {err_msg}", exc_info=True)
                self.switch_device_failed.emit(new_serial, err_msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_switch_device_success(self, res):
        try:
            self.serial = res.serial
            self._device_name = res.device_name
            self.handshake = res.handshake
            self.reader = res.reader
            self.controller = res.controller
            self.audio_reader = res.audio_reader
            self.audio_handshake = res.audio_handshake
            self.decoder = H264Decoder()
            self._stream_dead = False
            self._reconnecting = False

            self.setWindowTitle(f"MirrorDroid Ultra — {res.device_name} ({res.serial})")
            if hasattr(self, 'device_chip_label') and self.device_chip_label:
                self.device_chip_label.setText(res.device_name)
                self.device_chip_label.setToolTip(f"Connected: {res.device_name}\nSerial: {res.serial}\nResolution: {res.handshake.width}x{res.handshake.height}")
            if hasattr(self, 'device_conn_label') and self.device_conn_label:
                conn_type = "Wi-Fi 5GHz" if res.serial and ":" in str(res.serial) else "USB Cable"
                self.device_conn_label.setText(conn_type)
            if hasattr(self, 'device_mode_badge') and self.device_mode_badge:
                conn_badge = "LAN" if res.serial and ":" in str(res.serial) else "USB"
                self.device_mode_badge.setText(conn_badge)

            if hasattr(self, 'video_widget') and self.video_widget:
                self.video_widget.clear_overlay()
                self.video_widget._current_image = None
                self.video_widget.control_manager = self.controller
                self.video_widget.set_device_dimensions(res.handshake.width, res.handshake.height)

            # Dynamic reconnect callback for active serial
            def reconnect_active_device():
                s = self.settings_manager.current
                from client.session import start_device_session
                r = start_device_session(
                    serial=res.serial,
                    adb=self.adb,
                    max_size=s.max_size,
                    bit_rate=s.bit_rate,
                    max_fps=s.max_fps,
                    no_control=False,
                    audio_enabled=s.audio_enabled,
                    audio_dup=s.audio_dup,
                    audio_source=s.audio_source,
                    timeout=14.0
                )
                return r.reader, r.handshake, r.controller

            self.reconnect_callback = reconnect_active_device

            self._init_video_pipeline()
            self._init_audio_pipeline()

            # Ensure display surface is active and producing frames
            if self.adb and res.serial:
                self.adb.ensure_device_awake(res.serial)

            if hasattr(self, 'settings_manager'):
                self.settings_manager.current.last_serial = res.serial
                if ":" in res.serial:
                    self.settings_manager.current.last_wifi_ip = res.serial
                self.settings_manager.save()

            self.status_bar.showMessage(f"✔ Berhasil beralih ke {res.device_name} ({res.serial})", 5000)
            logger.info(f"Switched device successfully to {res.serial}")
        except Exception as e:
            logger.error(f"Error finalizing switch to {res.serial}: {e}", exc_info=True)
            self._on_switch_device_failed(res.serial, str(e))

    def _on_switch_device_failed(self, target_serial: str, err_msg: str):
        self.status_bar.showMessage(f"❌ Gagal beralih ke {target_serial}: {err_msg[:60]}", 6000)
        if hasattr(self, 'video_widget') and hasattr(self.video_widget, 'show_disconnected'):
            self.video_widget.show_disconnected(f"Gagal Beralih ke {target_serial}", err_msg)
        QMessageBox.warning(self, "Gagal Beralih Device", f"Tidak dapat terhubung ke {target_serial}:\n\n{err_msg}")

    def _launch_dual_screen(self, target_serial: str):
        """Launches a second MirrorDroid window for target_serial to run dual screens simultaneously."""
        from client.session import ACTIVE_WINDOWS
        # If another window is already mirroring this device, focus it
        for w in list(ACTIVE_WINDOWS):
            if w is not self and getattr(w, 'serial', None) == target_serial and getattr(w, 'isVisible', lambda: False)():
                w.activateWindow()
                w.raise_()
                self.status_bar.showMessage(f"Layar untuk {target_serial} sudah aktif di jendela lain.", 3000)
                return

        if target_serial == self.serial:
            self.status_bar.showMessage(f"Perangkat {target_serial} sudah aktif di jendela ini.", 3000)
            return

        self.status_bar.showMessage(f"Membuka layar baru untuk {target_serial}...", 3000)

        def worker():
            try:
                # Ensure device awake
                if self.adb:
                    try:
                        self.adb.ensure_device_awake(target_serial)
                    except Exception:
                        pass

                from client.session import start_device_session
                s = self.settings_manager.current
                res = start_device_session(
                    serial=target_serial,
                    adb=self.adb,
                    max_size=s.max_size,
                    bit_rate=s.bit_rate,
                    max_fps=s.max_fps,
                    no_control=False,
                    audio_enabled=s.audio_enabled,
                    audio_dup=s.audio_dup,
                    audio_source=s.audio_source,
                    timeout=12.0
                )
                self.dual_screen_ready.emit(res)
            except Exception as e:
                err_msg = str(e)
                logger.error(f"Failed to launch dual screen for {target_serial}: {err_msg}", exc_info=True)
                self.dual_screen_failed.emit(target_serial, err_msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dual_screen_failed(self, target_serial: str, err_msg: str):
        self.status_bar.showMessage(f"❌ Gagal membuka layar kedua ({target_serial}): {err_msg[:60]}", 6000)
        QMessageBox.warning(self, "Dual Screen Error", f"Gagal membuka layar kedua ({target_serial}):\n\n{err_msg}")

    def _on_dual_screen_ready(self, res):
        try:
            from client.session import register_window
            new_win = MainWindow(
                handshake=res.handshake,
                reader=res.reader,
                controller=res.controller,
                audio_reader=res.audio_reader,
                audio_handshake=res.audio_handshake,
                serial=res.serial,
                adb=self.adb,
            )
            register_window(new_win)

            new_win.setWindowTitle(f"MirrorDroid Ultra — {res.device_name} ({res.serial})")
            if hasattr(new_win, 'device_chip_label') and new_win.device_chip_label:
                new_win.device_chip_label.setText(res.device_name)
            if hasattr(new_win, 'device_conn_label') and new_win.device_conn_label:
                conn_type = "Wi-Fi 5GHz" if res.serial and ":" in str(res.serial) else "USB Cable"
                new_win.device_conn_label.setText(conn_type)
            if hasattr(new_win, 'device_mode_badge') and new_win.device_mode_badge:
                conn_badge = "LAN" if res.serial and ":" in str(res.serial) else "USB"
                new_win.device_mode_badge.setText(conn_badge)

            def reconnect_new_win():
                from client.session import start_device_session
                s = self.settings_manager.current
                r = start_device_session(
                    serial=res.serial,
                    adb=self.adb,
                    max_size=s.max_size,
                    bit_rate=s.bit_rate,
                    max_fps=s.max_fps,
                    no_control=False,
                    audio_enabled=s.audio_enabled,
                    audio_dup=s.audio_dup,
                    audio_source=s.audio_source,
                    timeout=14.0
                )
                return r.reader, r.handshake, r.controller

            new_win.reconnect_callback = reconnect_new_win

            # Smart multi-window positioning side-by-side
            curr_geom = self.geometry()
            screen_geom = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
            new_x = curr_geom.x() + curr_geom.width() + 16
            new_y = curr_geom.y()
            if screen_geom and (new_x + curr_geom.width() > screen_geom.right()):
                new_x = max(10, curr_geom.x() + 40)
                new_y = max(10, curr_geom.y() + 40)

            new_win.setGeometry(new_x, new_y, curr_geom.width(), curr_geom.height())
            new_win.show()
            new_win.raise_()
            if self.adb and res.serial:
                self.adb.ensure_device_awake(res.serial)
            self.status_bar.showMessage(f"❐ Dual screen aktif: {res.device_name} terbuka di jendela baru!", 5000)
        except Exception as e:
            logger.error(f"Error initializing dual screen window for {res.serial}: {e}", exc_info=True)
            QMessageBox.warning(self, "Dual Screen Error", f"Gagal menginisialisasi jendela kedua ({res.serial}):\n\n{e}")

    # Alias for compatibility
    _on_dual_screen_success = _on_dual_screen_ready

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
            if hasattr(self, 'video_widget') and self.video_widget:
                self.video_widget.clear_overlay()
                self.video_widget.update_frame(latest_frame)
            if getattr(self, '_recording', False) and getattr(self, '_recorder', None):
                self._recorder.write_video_frame(latest_frame)

    def _on_audio_pcm_chunk(self, pcm_bytes: bytes):
        if getattr(self, '_recording', False) and getattr(self, '_recorder', None):
            self._recorder.write_audio_pcm(pcm_bytes)

    def _init_audio_pipeline(self):
        if not self.audio_reader or not self.audio_handshake:
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setText("🎧 Audio: Off")
                self.mute_btn.setProperty("active", "false")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
                self._update_audio_btn_tooltip()
            return
        try:
            from client.audio import AudioPlayer, AudioThread
            self.audio_player = AudioPlayer(
                sample_rate=self.audio_handshake.sample_rate,
                channels=self.audio_handshake.channels,
                parent=self
            )
            if self.audio_player.error_message:
                logger.error(f"Cannot start audio pipeline: {self.audio_player.error_message}")
                self.status_bar.showMessage(f"Audio Error: {self.audio_player.error_message}", 5000)
                if hasattr(self, 'mute_btn'):
                    self.mute_btn.setText("🎧 Audio: Off")
                    self.mute_btn.setProperty("active", "false")
                    self.mute_btn.style().unpolish(self.mute_btn)
                    self.mute_btn.style().polish(self.mute_btn)
                    self._update_audio_btn_tooltip()
                return

            if hasattr(self, 'settings_manager'):
                s = self.settings_manager.current
                self.audio_player.set_volume(s.audio_volume)
                self.audio_player.set_muted(s.audio_muted)
            self.audio_thread = AudioThread(
                self.audio_reader, self.audio_handshake, self.audio_player, parent=self
            )
            self.audio_thread.audio_error.connect(self._on_audio_thread_error)
            self.audio_thread.stream_started.connect(self._on_audio_stream_started)
            self.audio_thread.pcm_ready.connect(self._on_audio_pcm_chunk)
            self.audio_thread.start()
            self._audio_expected = True
            if hasattr(self, 'mute_btn'):
                is_muted = self.audio_player.is_muted()
                self.mute_btn.setText("🔇 Audio: Muted" if is_muted else "⏳ Audio...")
                self.mute_btn.setProperty("active", "false" if is_muted else "true")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
            self._update_audio_btn_tooltip()
            logger.info("Audio pipeline initialized and awaiting first packet.")
        except Exception as e:
            logger.warning(f"Failed to initialize audio pipeline: {e}")

    def _open_audio_menu_from_button(self):
        if hasattr(self, 'mute_btn'):
            self._show_audio_context_menu(QPoint(0, self.mute_btn.height()))

    def _sync_audio_mute_button(self):
        if not hasattr(self, 'mute_btn'):
            return
        if self._is_apk_no_dev_mode:
            self._apply_dev_mode_feature_gates()
            return
        mode = getattr(self, '_audio_output_mode', 'only_laptop')
        is_running = bool(self.audio_player and self.audio_thread and self.audio_thread.isRunning())
        is_muted = self.audio_player.is_muted() if self.audio_player else getattr(self.settings_manager.current, 'audio_muted', False)
        is_streaming = bool(self.audio_thread and getattr(self.audio_thread, '_first_frame_emitted', False))

        if getattr(self, '_audio_connecting', False):
            self.mute_btn.setText("⏳ Audio...")
            self.mute_btn.setProperty("active", "false")
        elif mode == "only_phone":
            self.mute_btn.setText("📱 Only Phone ▾")
            self.mute_btn.setProperty("active", "false")
        elif not is_running and not self._audio_expected:
            self.mute_btn.setText("🎧 Audio: Off ▾")
            self.mute_btn.setProperty("active", "false")
        elif is_muted or mode == "muted":
            self.mute_btn.setText("🔇 Audio: Muted ▾")
            self.mute_btn.setProperty("active", "false")
        elif is_streaming:
            lbl = "🔊 Laptop+HP ▾" if (hasattr(self, 'settings_manager') and self.settings_manager.current.audio_dup) else "🎧 Only Laptop ▾"
            self.mute_btn.setText(lbl)
            self.mute_btn.setProperty("active", "true")
        else:
            self.mute_btn.setText("⏳ Audio...")
            self.mute_btn.setProperty("active", "false")

        self.mute_btn.style().unpolish(self.mute_btn)
        self.mute_btn.style().polish(self.mute_btn)
        self._update_audio_btn_tooltip()

    def _reapply_android_audio_routing(self):
        """Triggers async session reconnect cleanly when Android --audio-dup flag changed mid-session."""
        if not self.reconnect_callback or getattr(self, '_reconnecting', False) or getattr(self, '_closing', False):
            self.status_bar.showMessage("Pengaturan Duplikasi HP disimpan (berlaku setelah reconnect).", 4000)
            return
        self._reconnecting = True
        self.status_bar.showMessage("Mengalihkan rute speaker Android...", 3000)
        import threading
        def _worker():
            try:
                res = self.reconnect_callback()
                if self._closing:
                    if res and len(res) >= 3:
                        _close_quietly(res[0])
                        _close_quietly(res[2])
                    return
                if res and len(res) >= 3:
                    new_reader, new_hs, new_ctrl = res[0], res[1], res[2]
                    self.reconnect_finished.emit(True, new_reader, new_hs, new_ctrl, "")
                else:
                    self.reconnect_finished.emit(False, None, None, None, "Reconnect gagal")
            except Exception as exc:
                logger.warning(f"Audio routing reconnect skipped: {exc}")
                if not self._closing:
                    self.reconnect_finished.emit(False, None, None, None, str(exc))
        threading.Thread(target=_worker, daemon=True).start()

    def _set_audio_output_mode(self, mode: str):
        """
        Switches audio output cleanly between:
          - 'only_laptop': Play on PC speakers, mute phone speakers
          - 'only_phone': Stop/mute PC capture so phone speakers play natively while laptop is muted
          - 'both': Play on PC speakers and duplicate to Android speaker (Android 13+)
        """
        prev_dup = self.settings_manager.current.audio_dup if hasattr(self, 'settings_manager') else False
        self._audio_output_mode = mode

        if mode == "only_laptop":
            if hasattr(self, 'settings_manager'):
                self.settings_manager.current.audio_enabled = True
                self.settings_manager.current.audio_muted = False
                self.settings_manager.current.audio_dup = False
                self.settings_manager.save()
            if self.audio_player:
                self.audio_player.set_muted(False)
            self._audio_expected = True
            if prev_dup:
                self._stop_audio_pipeline()
                self._reapply_android_audio_routing()
            elif not self.audio_thread or not self.audio_thread.isRunning():
                self._start_audio_pipeline_async()
            self.status_bar.showMessage("🔊 Mode Audio: Only Laptop (HP Mute).", 3500)

        elif mode == "only_phone":
            if hasattr(self, 'settings_manager'):
                self.settings_manager.current.audio_muted = True
                self.settings_manager.save()
            self._audio_expected = False
            if self.audio_player:
                self.audio_player.set_muted(True)
            # Closing PC audio stream makes Android release REMOTE_SUBMIX immediately so phone speaker plays live
            self._stop_audio_pipeline()
            self.status_bar.showMessage("📱 Mode Audio: Only Phone (Laptop Mute — suara hanya di HP).", 4000)

        elif mode == "both":
            if hasattr(self, 'settings_manager'):
                self.settings_manager.current.audio_enabled = True
                self.settings_manager.current.audio_muted = False
                self.settings_manager.current.audio_dup = True
                self.settings_manager.save()
            if self.audio_player:
                self.audio_player.set_muted(False)
            self._audio_expected = True
            if not prev_dup:
                self._stop_audio_pipeline()
                self._reapply_android_audio_routing()
            elif not self.audio_thread or not self.audio_thread.isRunning():
                self._start_audio_pipeline_async()
            self.status_bar.showMessage("🔊 Mode Audio: Laptop + HP Aktif (Android 13+).", 3500)

        self._sync_audio_mute_button()

    def _toggle_audio_mute(self):
        if self.audio_player and self.audio_thread and self.audio_thread.isRunning():
            is_muted = not self.audio_player.is_muted()
            self.audio_player.set_muted(is_muted)
            if hasattr(self, 'settings_manager'):
                self.settings_manager.current.audio_muted = is_muted
                self.settings_manager.save()
            self._audio_output_mode = "muted" if is_muted else (
                "both" if getattr(self.settings_manager.current, 'audio_dup', False) else "only_laptop"
            )
            self._sync_audio_mute_button()
            self.status_bar.showMessage("Audio muted on PC." if is_muted else "Audio unmuted on PC.", 3000)
            return
        self._set_audio_output_mode("only_laptop")

    def _show_audio_context_menu(self, pos):
        if not PYSIDE_AVAILABLE:
            return
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid rgba(255, 255, 255, 0.15);
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item {
                padding: 7px 14px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #1e293b;
                color: #00f29b;
            }
        """)

        # 1. Primary Output Mode Options (Only Laptop vs Only Phone vs Both)
        is_running = bool(self.audio_player and self.audio_thread and self.audio_thread.isRunning())
        is_muted = self.audio_player.is_muted() if self.audio_player else False
        current_dup = self.settings_manager.current.audio_dup if hasattr(self, 'settings_manager') else False
        cur_mode = getattr(self, '_audio_output_mode', 'only_laptop')

        action_only_pc = menu.addAction("💻 Only Laptop (Suara di Laptop Saja, HP Mute)")
        action_only_pc.setCheckable(True)
        action_only_phone = menu.addAction("📱 Only Phone (Suara di HP Saja, Laptop Mute)")
        action_only_phone.setCheckable(True)
        action_dup_phone = menu.addAction("🔊 Laptop + HP (Duplikasi Speaker Android 13+)")
        action_dup_phone.setCheckable(True)

        if cur_mode == "only_phone" or (not is_running and not self._audio_expected and is_muted):
            action_only_phone.setChecked(True)
        elif current_dup:
            action_dup_phone.setChecked(True)
        else:
            action_only_pc.setChecked(True)

        menu.addSeparator()
        action_live = menu.addAction("🎧 Aktifkan / Unmute Audio Laptop")
        action_mute = menu.addAction("🔇 Bisukan Audio Laptop (Mute)")
        action_stop = menu.addAction("⏹ Matikan Audio Stream (Off)")

        # Available audio output devices on laptop
        from PySide6.QtMultimedia import QMediaDevices
        devices = QMediaDevices.audioOutputs()
        if devices:
            menu.addSeparator()
            dev_menu = menu.addMenu("🔊 Perangkat Output (Laptop)")
            current_dev_name = getattr(self.audio_player, 'device_name', '')
            for dev in devices:
                dev_action = dev_menu.addAction(dev.description())
                dev_action.setCheckable(True)
                if dev.description() in current_dev_name:
                    dev_action.setChecked(True)
                dev_action.triggered.connect(lambda checked, d=dev: self._switch_audio_output_device(d))

        if is_running and not is_muted:
            action_live.setEnabled(False)
        if is_running and is_muted:
            action_mute.setEnabled(False)
        if not is_running:
            action_mute.setEnabled(False)
            action_stop.setEnabled(False)

        chosen = menu.exec(self.mute_btn.mapToGlobal(pos))
        if chosen == action_only_pc:
            self._set_audio_output_mode("only_laptop")
        elif chosen == action_only_phone:
            self._set_audio_output_mode("only_phone")
        elif chosen == action_dup_phone:
            self._set_audio_output_mode("both")
        elif chosen == action_live:
            if not is_running:
                self._set_audio_output_mode("both" if current_dup else "only_laptop")
            elif self.audio_player:
                self.audio_player.set_muted(False)
                if hasattr(self, 'settings_manager'):
                    self.settings_manager.current.audio_muted = False
                    self.settings_manager.save()
                self._audio_output_mode = "both" if current_dup else "only_laptop"
                self._sync_audio_mute_button()
        elif chosen == action_mute:
            if self.audio_player:
                self.audio_player.set_muted(True)
                if hasattr(self, 'settings_manager'):
                    self.settings_manager.current.audio_muted = True
                    self.settings_manager.save()
                self._audio_output_mode = "muted"
                self._sync_audio_mute_button()
        elif chosen == action_stop:
            self._audio_expected = False
            self._audio_output_mode = "off"
            self._stop_audio_pipeline()
            self._sync_audio_mute_button()
            self.status_bar.showMessage("Audio stream dimatikan.", 3000)

    def _switch_audio_output_device(self, device):
        if self.audio_player:
            self.audio_player.set_output_device(device)
            dev_name = self.audio_player.device_name
            vol = int(self.audio_player.get_volume() * 100)
            self.status_bar.showMessage(f"Audio output dialihkan ke: {dev_name} ({vol}% volume)", 3500)
            self._update_audio_btn_tooltip()

    def _update_audio_btn_tooltip(self):
        if hasattr(self, 'mute_btn'):
            if self._is_apk_no_dev_mode:
                self.mute_btn.setToolTip("Untuk memakai fitur ini, sambungkan dengan Dev Mode.")
                return
            dup_mode = "Duplikasi HP" if (hasattr(self, 'settings_manager') and self.settings_manager.current.audio_dup) else "HP Mute (Hanya Laptop)"
            if self.audio_player:
                dev = self.audio_player.device_name
                vol = int(self.audio_player.get_volume() * 100)
                muted = self.audio_player.is_muted()
                written = self.audio_player.total_pcm_written
                is_live = getattr(self.audio_thread, '_first_frame_emitted', False)
                status = "Muted" if muted else ("Live" if is_live else "Buffering...")
                self.mute_btn.setToolTip(
                    f"Audio: {status} ({dup_mode}) | Volume: {vol}%\n"
                    f"Output: {dev} | Written: {written}B\n"
                    f"Klik: Toggle Mute | Klik Kanan: Opsi & Rute Audio"
                )
            else:
                self.mute_btn.setToolTip(f"Audio: Off ({dup_mode})\nKlik: Aktifkan Audio | Klik Kanan: Opsi & Rute Audio")

    def _stop_audio_pipeline(self):
        if getattr(self, '_audio_worker', None):
            try:
                self._audio_worker.stop()
                if self._audio_worker.isRunning():
                    self._audio_worker.wait(1000)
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
        self._update_audio_btn_tooltip()

    def _start_audio_pipeline_async(self):
        if getattr(self, '_audio_connecting', False):
            return
        self._audio_connecting = True
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setText("⏳ Audio...")
            self.mute_btn.setEnabled(False)
        self.status_bar.showMessage("Connecting to device audio stream...", 3000)

        is_wifi = hasattr(self, 'serial') and self.serial and ":" in self.serial
        target_ip = None
        if is_wifi:
            target_ip = self.serial.split(":")[0]
        elif hasattr(self, 'settings_manager') and self.settings_manager.current.last_wifi_ip:
            candidate = self.settings_manager.current.last_wifi_ip.split(":")[0]
            if candidate and candidate != "127.0.0.1":
                target_ip = candidate

        audio_port = getattr(self.audio_reader, 'port', None) or getattr(self, 'audio_port', None)
        if not audio_port:
            if not is_wifi and hasattr(self, 'serial') and self.serial:
                try:
                    from client.session import allocate_device_ports
                    _, _, audio_port = allocate_device_ports(self.serial, getattr(self, 'adb', None))
                except Exception:
                    audio_port = 27185
            else:
                audio_port = 27185
        self.audio_port = audio_port

        hosts = []
        if is_wifi and target_ip and target_ip != "127.0.0.1":
            # For Wi-Fi devices, connect directly to phone LAN IP without falling back to localhost
            hosts = [target_ip]
        else:
            # For USB devices, ensure ADB forward is actively established before connecting to localhost
            if hasattr(self, 'adb') and self.adb and hasattr(self, 'serial') and self.serial and ":" not in self.serial:
                try:
                    self.adb.forward(self.serial, audio_port, getattr(self.adb, 'SOCKET_NAME_AUDIO', 'mirrordroid_audio'))
                    logger.info(f"ADB audio forward established for {self.serial} on 127.0.0.1:{audio_port}")
                except Exception as e:
                    logger.warning(f"Failed to forward audio port over USB ADB: {e}")
                    self._audio_connecting = False
                    if hasattr(self, 'mute_btn'):
                        self.mute_btn.setEnabled(True)
                        self.mute_btn.setText("🎧 Audio: Off")
                        self.mute_btn.setProperty("active", "false")
                        self.mute_btn.style().unpolish(self.mute_btn)
                        self.mute_btn.style().polish(self.mute_btn)
                    self.status_bar.showMessage(f"Audio: Gagal forward port USB ADB ({e})", 4000)
                    return
            hosts = ["127.0.0.1"]

        self._audio_worker = AudioConnectWorker(hosts, audio_port, timeout=3.5, parent=self)
        self._audio_worker.connected.connect(self._on_audio_connected)
        self._audio_worker.failed.connect(self._on_audio_failed)
        self._audio_worker.start()

    @Slot(object, object)
    def _on_audio_connected(self, reader, handshake):
        self._audio_connecting = False
        self.audio_reader = reader
        self.audio_handshake = handshake
        try:
            from client.audio import AudioPlayer, AudioThread
            self.audio_player = AudioPlayer(
                sample_rate=handshake.sample_rate,
                channels=handshake.channels,
                parent=self
            )
            if self.audio_player.error_message:
                logger.error(f"Audio connected but sink failed: {self.audio_player.error_message}")
                self.status_bar.showMessage(f"Audio Error: {self.audio_player.error_message}", 5000)
                if hasattr(self, 'mute_btn'):
                    self.mute_btn.setEnabled(True)
                    self.mute_btn.setText("🎧 Audio: Off")
                    self.mute_btn.setProperty("active", "false")
                    self.mute_btn.style().unpolish(self.mute_btn)
                    self.mute_btn.style().polish(self.mute_btn)
                    self._update_audio_btn_tooltip()
                return

            if hasattr(self, 'settings_manager'):
                s = self.settings_manager.current
                self.audio_player.set_volume(s.audio_volume)
                self.audio_player.set_muted(s.audio_muted)
            self.audio_thread = AudioThread(
                self.audio_reader, self.audio_handshake, self.audio_player, parent=self
            )
            self.audio_thread.audio_error.connect(self._on_audio_thread_error)
            self.audio_thread.stream_started.connect(self._on_audio_stream_started)
            self.audio_thread.pcm_ready.connect(self._on_audio_pcm_chunk)
            self.audio_thread.start()
            self._audio_expected = True
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setEnabled(True)
                is_muted = self.audio_player.is_muted()
                self.mute_btn.setText("🔇 Audio: Muted" if is_muted else "⏳ Audio...")
                self.mute_btn.setProperty("active", "false" if is_muted else "true")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
            dev_name = getattr(self.audio_player, 'device_name', 'Laptop Audio')
            vol = int(self.audio_player.get_volume() * 100)
            self.status_bar.showMessage(f"Audio tersambung, buffering ke {dev_name} ({vol}% volume)...", 3000)
            self._update_audio_btn_tooltip()
            logger.info("Audio pipeline connected, waiting for first packet.")
        except Exception as e:
            logger.warning(f"Failed to start audio playback: {e}")
            self.status_bar.showMessage(f"Audio playback error: {e}", 4000)
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setEnabled(True)
                self.mute_btn.setText("🎧 Audio: Off")
                self.mute_btn.setProperty("active", "false")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
                self._update_audio_btn_tooltip()

    @Slot()
    def _on_audio_stream_started(self):
        if hasattr(self, 'mute_btn') and self.audio_player:
            self._audio_output_mode = "muted" if self.audio_player.is_muted() else (
                "both" if (hasattr(self, 'settings_manager') and self.settings_manager.current.audio_dup) else "only_laptop"
            )
            self._sync_audio_mute_button()
            dev_name = getattr(self.audio_player, 'device_name', 'Laptop Audio')
            vol = int(self.audio_player.get_volume() * 100)
            self.status_bar.showMessage(f"Audio Live: output ke {dev_name} ({vol}% volume)", 4000)
        else:
            self.status_bar.showMessage("Audio streaming live.", 3000)

    @Slot(str)
    def _on_audio_thread_error(self, err_msg: str):
        logger.warning(f"Audio stream error: {err_msg}")
        self._stop_audio_pipeline()
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setEnabled(True)
            self._sync_audio_mute_button()
        self.status_bar.showMessage(f"Audio: {err_msg}", 4000)

    @Slot(str)
    def _on_audio_failed(self, error: str):
        self._audio_connecting = False
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setEnabled(True)
            self._sync_audio_mute_button()
        self.status_bar.showMessage(f"Audio: Gagal tersambung ke {error}", 4000)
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

    def _top_level_window(self) -> QWidget:
        win = self.window()
        return win if (win is not None and win is not self) else self

    def _toggle_fullscreen(self):
        host = self._top_level_window()
        is_fs = bool(
            host.isFullScreen()
            or (host.windowState() & Qt.WindowState.WindowFullScreen)
            or getattr(self.video_widget, "fullscreen_mode", False)
        )
        if is_fs:
            if getattr(self, "_was_maximized_before_fullscreen", False):
                host.showMaximized()
            else:
                host.showNormal()
            self.video_widget.fullscreen_mode = False
            self.overlay_container._top_overlay_pinned = False
            self.overlay_container.hide_top_overlay(force=True)
            if hasattr(self, 'menu_toggle_btn'):
                self.menu_toggle_btn.setText("▼ Menu")
            if hasattr(self, 'fullscreen_btn'):
                self.fullscreen_btn.setText("⛶ Full")
                self.fullscreen_btn.setChecked(False)
            if hasattr(self, 'pin_overlay_btn'):
                self.pin_overlay_btn.setText("📌")
                self.pin_overlay_btn.setChecked(False)
            if hasattr(host, "_update_top_bar_visibility"):
                host._update_top_bar_visibility()
            self.overlay_container.update_overlay_geometry()
            self.status_bar.showMessage("Keluar dari Layar Penuh.", 2500)
        else:
            self._was_maximized_before_fullscreen = bool(
                host.isMaximized() or (host.windowState() & Qt.WindowState.WindowMaximized)
            )
            if hasattr(host, "top_bar") and host.top_bar is not None:
                host.top_bar.setVisible(False)
            host.showFullScreen()
            self.overlay_container.hide_bottom_overlay()
            self.video_widget.fullscreen_mode = True
            self.overlay_container._top_overlay_pinned = False
            self.overlay_container.hide_top_overlay(force=True)
            if hasattr(self, 'menu_toggle_btn'):
                self.menu_toggle_btn.setText("▼ Menu")
            if hasattr(self, 'fullscreen_btn'):
                self.fullscreen_btn.setText("✕ Exit")
                self.fullscreen_btn.setChecked(True)
            if hasattr(self, 'pin_overlay_btn'):
                self.pin_overlay_btn.setText("📌")
                self.pin_overlay_btn.setChecked(False)
            self.overlay_container.update_overlay_geometry()
            self.status_bar.showMessage("Mode Layar Penuh aktif (F11 / Esc untuk keluar).", 2500)
        self.video_widget.setFocus()

    def _cycle_scale_mode(self):
        mode = self.video_widget.toggle_scale_mode()
        labels = {
            "fit": "⛶ Rasio",
            "fill": "⛶ Penuh",
        }
        if hasattr(self, 'scale_mode_btn'):
            self.scale_mode_btn.setText(labels.get(mode, "⛶ Rasio"))
        desc = "Rasio Asli (1:1 tanpa distorsi)" if mode == "fit" else "Penuhi Layar"
        self.status_bar.showMessage(f"Mode tampilan: {desc}", 2500)

    def _toggle_top_overlay(self):
        visible = self.overlay_container.toggle_top_overlay()
        if hasattr(self, 'menu_toggle_btn'):
            self.menu_toggle_btn.setText("▲ Tutup" if visible else "▼ Menu")
        status_txt = "ditampilkan" if visible else "disembunyikan (F12)"
        self.status_bar.showMessage(f"Overlay Menu {status_txt}.", 2500)

    def _toggle_pin_overlay(self):
        is_pinned = self.overlay_container.toggle_pin_overlay()
        if hasattr(self, 'pin_overlay_btn'):
            if is_pinned:
                self.pin_overlay_btn.setText("📌 On")
                self.pin_overlay_btn.setChecked(True)
                self.status_bar.showMessage("Overlay Menu disematkan di atas.", 2500)
            else:
                self.pin_overlay_btn.setText("📌")
                self.pin_overlay_btn.setChecked(False)
                self.status_bar.showMessage("Overlay Menu auto-hide.", 2500)

    def _toggle_status_bar_overlay(self):
        visible = self.overlay_container.toggle_bottom_overlay()
        if hasattr(self, 'status_toggle_btn'):
            self.status_toggle_btn.setChecked(visible)
            self.status_toggle_btn.setText("📊 Status")
        status_txt = "ditampilkan" if visible else "disembunyikan (F9)"
        self.status_bar.showMessage(f"Overlay Status Bar {status_txt}.", 2500)

    def _on_escape_pressed(self):
        host = self._top_level_window()
        if (
            host.isFullScreen()
            or (host.windowState() & Qt.WindowState.WindowFullScreen)
            or getattr(self.video_widget, "fullscreen_mode", False)
        ):
            self._toggle_fullscreen()
        else:
            self._on_back_clicked()

    def _toggle_hud(self):
        self.video_widget.show_hud = not self.video_widget.show_hud
        self.video_widget.update()

    def _toggle_always_on_top(self, enabled: bool):
        host = self._top_level_window()
        was_fullscreen = bool(
            host.isFullScreen()
            or (host.windowState() & Qt.WindowState.WindowFullScreen)
            or getattr(self.video_widget, "fullscreen_mode", False)
        )
        was_maximized = bool(host.isMaximized() or (host.windowState() & Qt.WindowState.WindowMaximized))
        host.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_fullscreen:
            host.showFullScreen()
            self.status_bar.hide()
            self.video_widget.fullscreen_mode = True
        elif was_maximized:
            host.showMaximized()
        else:
            host.show()
        host.raise_()
        host.activateWindow()
        self.settings_manager.current.always_on_top = enabled
        self.settings_manager.save()
        self.status_bar.showMessage(
            "Window pinned on top" if enabled else "Window un-pinned", 3000
        )

    def _update_usb_repair_visibility(self):
        show_repair = self.usb_repair_callback is not None and self._usb_fault
        self.usb_repair_btn.setVisible(show_repair)
        if show_repair and hasattr(self, 'status_bar'):
            self.status_bar.setVisible(True)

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
            if self._embedded_in_workspace:
                self.video_widget.show_overlay(f"Stream terputus: {message}")
            else:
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
            self.status_bar.showMessage("Phone connected - restarting stream...", 0)
            return
        is_wifi = hasattr(self, 'serial') and self.serial and ":" in str(self.serial)
        if self.usb_repair_callback is not None and not is_wifi:
            self._usb_fault = True
            self._update_usb_repair_visibility()
            self.video_widget.show_overlay("USB link lost - re-plug or Repair USB")
            self.status_bar.showMessage("Phone not visible via ADB - use Repair USB", 0)
        else:
            self._usb_fault = False
            self._update_usb_repair_visibility()
            self.video_widget.show_overlay("Wi-Fi link lost - reconnecting...")
            self.status_bar.showMessage("Phone disconnected from Wi-Fi - retrying...", 0)

    def _reconnect_worker(self):
        last_error = "connection lost"
        attempt = 0
        max_attempts = self.max_reconnect_attempts if self.max_reconnect_attempts > 0 else 5
        is_wifi = hasattr(self, 'serial') and self.serial and ":" in str(self.serial)
        while not self._closing:
            attempt += 1
            if is_wifi:
                self.reconnect_status.emit(f"Koneksi Wi-Fi terputus - menyambung ulang... (percobaan {attempt}/{max_attempts})")
            else:
                self.reconnect_status.emit(f"Reconnecting... (attempt {attempt}/{max_attempts})")
            try:
                reader, handshake, controller = self.reconnect_callback()
            except Exception as e:
                last_error = str(e) or e.__class__.__name__
                lowered = last_error.lower()
                if not is_wifi and ("not visible" in lowered or "usb" in lowered or "offline" in lowered):
                    message = "USB link lost - re-plug or Repair USB" if attempt >= 3 else "USB link lost - retrying..."
                    self.reconnect_status.emit(message)
                elif is_wifi:
                    message = f"Koneksi Wi-Fi terputus - mencoba ulang ({attempt}/{max_attempts})..."
                    self.reconnect_status.emit(message)
                else:
                    self.reconnect_status.emit(f"Retrying - {last_error} (attempt {attempt}/{max_attempts})")
                if attempt >= max_attempts:
                    break
                delay_end = time.time() + min(1.5 + attempt * 1.0, 6.0)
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
        is_wifi = hasattr(self, 'serial') and self.serial and ":" in str(self.serial)
        if not is_wifi and "usb link lost" in message.lower():
            self.video_widget.show_overlay(message)
            self._usb_fault = True
            self._update_usb_repair_visibility()
        elif is_wifi:
            self.video_widget.show_overlay(message)
            self._usb_fault = False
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
            if hasattr(controller, 'screen_power_state_signal'):
                controller.screen_power_state_signal.connect(self._on_device_screen_power_state)

        self._device_name = handshake.device_name
        self.device_chip_label.setText(self._device_name)
        self.video_widget.set_device_dimensions(handshake.width, handshake.height)

        self.decoder.close()
        self.decoder = H264Decoder()
        self._stream_dead = False
        self._init_video_pipeline()

        if self._audio_expected or (hasattr(self, 'audio_player') and self.audio_player is not None):
            self._stop_audio_pipeline()
            self._start_audio_pipeline()

        if getattr(self, '_screen_power_off', False):
            sent = False
            if self.controller:
                try:
                    res = self.controller.set_screen_power_mode(0)
                    sent = (res is not False)
                except Exception:
                    pass
            if not sent:
                self._sync_adb_screen_power(0)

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
        if hasattr(self, 'right_vol_slider'):
            cur = self.right_vol_slider.value()
            self.right_vol_slider.setValue(max(0, cur - 5))
        if self.controller:
            try:
                self.controller.press_volume_down()
            except Exception as e:
                logger.error(f"Failed to send volume down: {e}")

    def _on_vol_up_clicked(self):
        if hasattr(self, 'right_vol_slider'):
            cur = self.right_vol_slider.value()
            self.right_vol_slider.setValue(min(100, cur + 5))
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

    def _sync_screen_off_buttons(self):
        is_off = bool(getattr(self, "_screen_power_off", False))
        if hasattr(self, "screen_off_btn") and self.screen_off_btn:
            self.screen_off_btn.blockSignals(True)
            self.screen_off_btn.setChecked(is_off)
            self.screen_off_btn.setText("☀️ Layar On" if is_off else "🌙 Layar Off")
            self.screen_off_btn.blockSignals(False)
        if hasattr(self, "right_screen_off_btn") and self.right_screen_off_btn:
            self.right_screen_off_btn.blockSignals(True)
            self.right_screen_off_btn.setChecked(is_off)
            self.right_screen_off_btn.setText("☀️" if is_off else "🌙")
            self.right_screen_off_btn.blockSignals(False)

    def _apply_initial_screen_off(self):
        if self._closing or self._reconnecting:
            return
        self._screen_power_off = True
        sent = False
        if self.controller:
            try:
                res = self.controller.set_screen_power_mode(0)
                sent = (res is not False)
            except Exception:
                pass
        if not sent:
            self._sync_adb_screen_power(0)
        self._sync_screen_off_buttons()
        self.status_bar.showMessage("LCD fisik HP dinonaktifkan (Mirroring tetap aktif).", 4000)

    def _sync_adb_screen_power(self, mode: int):
        """Asynchronously disables or restores the physical phone LCD & backlight via ADB."""
        if hasattr(self, 'adb') and self.adb and hasattr(self, 'serial') and self.serial:
            def _worker():
                try:
                    cmd = (
                        f"CLASSPATH=/data/local/tmp/mirrordroid-server.jar "
                        f"app_process -Djava.class.path=/data/local/tmp/mirrordroid-server.jar "
                        f"/ com.mirrordroid.Server --set-screen-power {int(mode)} >/dev/null 2>&1 || true"
                    )
                    self.adb.shell(self.serial, cmd)
                except Exception as e:
                    logger.debug(f"ADB screen power notice: {e}")
            threading.Thread(target=_worker, daemon=True).start()

    def _on_device_screen_power_state(self, mode: int):
        """Syncs desktop UI buttons when physical Power button wakes the phone LCD."""
        is_off = (mode == 0)
        self._screen_power_off = is_off
        self._sync_screen_off_buttons()
        if not is_off:
            self.status_bar.showMessage("LCD fisik HP diaktifkan kembali lewat tombol Power.", 3000)

    def _toggle_screen_power(self):
        self._screen_power_off = not getattr(self, "_screen_power_off", False)
        mode = 0 if self._screen_power_off else 2
        sent = False
        if self.controller:
            try:
                res = self.controller.set_screen_power_mode(mode)
                sent = (res is not False)
            except Exception as e:
                logger.debug(f"Control socket screen power notice: {e}")
        if not sent:
            self._sync_adb_screen_power(mode)
        self._sync_screen_off_buttons()
        if self._screen_power_off:
            self.status_bar.showMessage("LCD fisik HP dinonaktifkan (Hemat Daya).", 3000)
        else:
            self.status_bar.showMessage("LCD fisik HP diaktifkan kembali.", 3000)

    def _toggle_game_mode(self):
        new_state = not self.video_widget.game_mode_enabled
        self.video_widget.set_game_mode(new_state)
        s = self.settings_manager.current
        s.game_mode = new_state
        self.settings_manager.save(s)
        if hasattr(self, 'game_mode_btn'):
            self.game_mode_btn.setChecked(new_state)
        if hasattr(self, 'right_game_btn'):
            self.right_game_btn.setChecked(new_state)
        if hasattr(self, 'video_widget'):
            self.video_widget.save_current_keymap()
        if new_state:
            self.status_bar.showMessage("🎮 Game Mode Aktif: WASD analog • Klik 'Atur Tombol' untuk atur posisi di layar", 4500)
        else:
            self.status_bar.showMessage("Game Mode Dinonaktifkan", 2500)

    def _toggle_on_screen_keymapper(self):
        """Toggles the visual on-screen keymapper editor directly on the live stream."""
        is_edit = self.video_widget.toggle_keymapper_edit_mode()
        if hasattr(self, 'edit_keymap_btn'):
            self.edit_keymap_btn.setChecked(is_edit)
        if hasattr(self, 'game_mode_btn'):
            self.game_mode_btn.setChecked(self.video_widget.game_mode_enabled)
        if hasattr(self, 'right_game_btn'):
            self.right_game_btn.setChecked(self.video_widget.game_mode_enabled)
        if is_edit:
            self.status_bar.showMessage("🎯 Mode Atur Tombol: Geser tombol langsung di layar game • Klik layar untuk tambah tombol baru", 5000)
        else:
            self.status_bar.showMessage("Mode Atur Tombol Selesai & Disimpan", 3000)

    def _on_keymapper_mode_changed(self, is_edit: bool):
        if hasattr(self, 'edit_keymap_btn'):
            self.edit_keymap_btn.setChecked(is_edit)
        if hasattr(self, 'game_mode_btn'):
            self.game_mode_btn.setChecked(self.video_widget.game_mode_enabled)
        if hasattr(self, 'right_game_btn'):
            self.right_game_btn.setChecked(self.video_widget.game_mode_enabled)

    def _on_keymap_saved(self, profile_name: str, keymap: dict):
        self.status_bar.showMessage(f"✔ Tata letak tombol game [{profile_name.upper()}] berhasil disimpan!", 3500)

    def _open_game_controls_dialog(self):
        """Opens the Game Controls Studio Dialog for Opacity & Profile presets."""
        try:
            from client.ui.game_controls_dialog import GameControlsDialog
            dlg = GameControlsDialog(self.settings_manager, self.video_widget, parent=self)
            if dlg.exec():
                s = self.settings_manager.current
                if hasattr(self, 'game_mode_btn'):
                    self.game_mode_btn.setChecked(s.game_mode)
                if hasattr(self, 'right_game_btn'):
                    self.right_game_btn.setChecked(s.game_mode)
                self.video_widget.load_keymap_profile(s.joystick_profile, self.settings_manager)
                self.video_widget.update_game_settings(
                    s.joystick_x, s.joystick_y, s.joystick_radius,
                    s.joystick_opacity, s.joystick_profile, s.extra_keys_enabled,
                    getattr(s, 'button_radius_scale', 1.0)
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
            self.scale_mode_btn.setText("⛶ Rasio")
        host = self._top_level_window()
        if not host.isFullScreen() and self.handshake.width > 0 and self.handshake.height > 0:
            screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
            if screen:
                dev_w = self.handshake.width
                dev_h = self.handshake.height
                if dev_h > dev_w:
                    avail_h = max(560, screen.height() - 60)
                    content_w = round(avail_h * (dev_w / dev_h))
                    target_w = max(480, min(screen.width() - 60, content_w + 120))
                    host.resize(target_w, avail_h)
                else:
                    avail_w = min(screen.width() - 60, 1440)
                    content_h = round(avail_w * (dev_h / dev_w))
                    target_h = max(520, min(screen.height() - 60, content_h + 60))
                    host.resize(avail_w, target_h)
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
        self.settings_manager.current = settings
        if settings.audio_enabled:
            if not self.audio_thread or not getattr(self.audio_thread, '_running', False):
                self._start_audio_pipeline()
        else:
            if self.audio_thread:
                self._stop_audio_pipeline()

        if self.audio_player:
            self.audio_player.set_volume(settings.audio_volume)
            self.audio_player.set_muted(settings.audio_muted)
        if not settings.audio_enabled:
            self._audio_output_mode = "only_phone" if settings.audio_muted else "off"
        elif settings.audio_muted:
            self._audio_output_mode = "muted"
        else:
            self._audio_output_mode = "both" if settings.audio_dup else "only_laptop"
        self._sync_audio_mute_button()

        if self.serial and self.adb:
            try:
                self.adb.set_stay_awake(self.serial, bool(settings.stay_awake))
                self._stay_awake_applied = bool(settings.stay_awake)
            except Exception:
                pass
        if bool(settings.turn_screen_off) != getattr(self, "_screen_power_off", False):
            if hasattr(self, "control_manager") and self.control_manager:
                try:
                    self.control_manager.set_screen_power_mode(0 if settings.turn_screen_off else 2)
                    self._screen_power_off = bool(settings.turn_screen_off)
                except Exception:
                    pass

        self.status_bar.showMessage("Pengaturan berhasil disimpan.", 3000)

    def _on_switch_to_laptop_clicked(self):
        if hasattr(self, 'screen_laptop_btn'):
            self.screen_laptop_btn.setChecked(False)
        if hasattr(self, 'screen_hp_btn'):
            self.screen_hp_btn.setChecked(True)
        self._open_remote_pc()

    def _open_remote_pc(self):
        if callable(self.on_switch_to_remote_pc):
            self.on_switch_to_remote_pc()
            return
        from client.ui.remote_dialog import RemotePcDialog
        dlg = RemotePcDialog(parent=self, auto_start=True)
        dlg.exec()

    def _open_help(self):
        from client.ui.help_dialog import HelpDialog
        dlg = HelpDialog(parent=self)
        dlg.exec()

    def changeEvent(self, event):
        """
        Detects window activation loss (e.g. Snipping tool Win+Shift+S, Alt+Tab, Start menu)
        and immediately releases any active multi-touch pointers, WASD virtual joystick,
        or mouse touch on the Android phone.
        """
        if event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowDeactivate):
            if not self.isActiveWindow() and hasattr(self, 'video_widget') and self.video_widget:
                self.video_widget._release_all_touches_and_keys()
        super().changeEvent(event)

    def closeEvent(self, event):
        self._closing = True
        logger.info("MainWindow closing, shutting down pipelines...")
        self.telemetry_timer.stop()

        if getattr(self, '_recording', False) and getattr(self, '_recorder', None):
            try:
                self._recorder.stop()
                self._recorder = None
            except Exception:
                pass

        if hasattr(self, 'settings_manager'):
            try:
                self.settings_manager.current.window_geometry = bytes(self.saveGeometry())
                if hasattr(self, 'video_widget'):
                    if hasattr(self.settings_manager, 'save_keymap'):
                        self.video_widget.save_current_keymap()
                    self.settings_manager.current.game_mode = self.video_widget.game_mode_enabled
                    self.settings_manager.current.joystick_profile = self.video_widget.joystick_profile
                    self.settings_manager.current.joystick_x = self.video_widget.joystick_pos[0]
                    self.settings_manager.current.joystick_y = self.video_widget.joystick_pos[1]
                    self.settings_manager.current.joystick_radius = self.video_widget.joystick_radius
                    self.settings_manager.current.joystick_opacity = self.video_widget.joystick_opacity
                    self.settings_manager.current.button_radius_scale = getattr(self.video_widget, 'button_radius_scale', 1.0)
                    self.settings_manager.current.extra_keys_enabled = getattr(self.video_widget, 'extra_keys_enabled', True)
                if hasattr(self, 'serial') and self.serial:
                    self.settings_manager.current.last_serial = self.serial
                    if ":" in self.serial:
                        self.settings_manager.current.last_wifi_ip = self.serial
                self.settings_manager.save()
            except Exception as e:
                logger.warning(f"Failed to save window geometry/settings: {e}")

        if getattr(self, '_screen_power_off', False):
            if self.controller:
                try:
                    self.controller.set_screen_power_mode(2)
                except Exception:
                    pass
            self._sync_adb_screen_power(2)

        if getattr(self, '_stay_awake_applied', False) and hasattr(self, 'adb') and self.serial:
            try:
                self.adb.set_stay_awake(self.serial, False)
            except Exception:
                pass

        self._stop_audio_pipeline()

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

        try:
            from client.session import unregister_window, ACTIVE_WINDOWS
            unregister_window(self)
            remaining = [w for w in ACTIVE_WINDOWS if w is not self and getattr(w, 'isVisible', lambda: False)()]
        except Exception:
            remaining = []

        if self.serial and hasattr(self, 'adb') and self.adb:
            other_using = any(
                w is not self and getattr(w, 'serial', None) == self.serial and getattr(w, 'isVisible', lambda: False)()
                for w in remaining
            )
            if not other_using:
                try:
                    self.adb.kill_server(self.serial)
                    self.adb.remove_all_forwards(self.serial)
                except Exception:
                    pass

        logger.info("MainWindow cleanup complete.")
        super().closeEvent(event)
        if not remaining and not getattr(self, '_embedded_in_workspace', False):
            QApplication.quit()
