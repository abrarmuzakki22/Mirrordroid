# client/ui/remote_dialog.py
# Remote PC Transmission & Cloud Access Manager for MirrorDroid.
# Provides secure Google OIDC remote access, WebRTC desktop screen broadcasting,
# pairing approval workflow, and persistent stream safety controls.

import ctypes
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional, Tuple, Dict, Any

try:
    from PySide6.QtCore import Qt, QTimer, Signal, QObject, QPointF
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QFont
    from PySide6.QtWidgets import (
        QDialog,
        QVBoxLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QLineEdit,
        QCheckBox,
        QComboBox,
        QFrame,
        QListWidget,
        QListWidgetItem,
        QTabWidget,
        QStackedWidget,
        QScrollArea,
        QButtonGroup,
        QWidget,
        QMessageBox,
        QApplication,
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class QDialog:
        pass
    class QObject:
        pass
    class QPixmap:
        pass

from client.settings import SettingsManager
from client.auth import GoogleAuthManager
from client.tunnel import TunnelManager, get_primary_lan_ip, get_lan_ips
from client.windows_startup import set_windows_autostart

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

logger = logging.getLogger("MirrorDroid.RemoteDialog")


def set_sleep_prevention(prevent: bool):
    """
    Prevents Windows from entering sleep / screen timeout while remote control is active.
    ES_CONTINUOUS        = 0x80000000
    ES_SYSTEM_REQUIRED   = 0x00000001
    ES_DISPLAY_REQUIRED  = 0x00000002
    """
    if os.name != "nt":
        return
    try:
        if prevent:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)
        else:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
    except Exception as e:
        logger.debug(f"SetThreadExecutionState error: {e}")


def get_node_path() -> str:
    """Locates node.exe binary across PATH and standard install directories."""
    p = shutil.which("node")
    if p and os.path.exists(p):
        return p
    for candidate in [
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\node\node.exe"),
    ]:
        if os.path.isfile(candidate):
            return candidate
    return "node"


def get_python_path() -> str:
    """Locates python.exe with necessary packages (mss, aiortc, websockets)."""
    if not getattr(sys, "frozen", False):
        return sys.executable

    for candidate in [
        r"C:\Users\PROCOM\AppData\Local\Python\pythoncore-3.14-64\python.exe",
        r"C:\Users\PROCOM\AppData\Local\Microsoft\WindowsApps\python.exe",
        shutil.which("python3") or "",
        shutil.which("python") or "",
        r"C:\Python314\python.exe",
        r"C:\Python312\python.exe",
        r"C:\Python311\python.exe",
    ]:
        if candidate and os.path.isfile(candidate):
            return candidate

    py_launcher = shutil.which("py")
    if py_launcher:
        return py_launcher

    return "python"


def get_component_paths() -> Tuple[str, str]:
    """Locates signaling_dir and sender_dir across dev and bundled environments."""
    candidates = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(sys._MEIPASS)
        candidates.append(os.path.join(sys._MEIPASS, "_internal"))

    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    curr = exe_dir
    for _ in range(4):
        candidates.append(curr)
        candidates.append(os.path.join(curr, "_internal"))
        curr = os.path.dirname(curr)

    file_dir = os.path.dirname(os.path.abspath(__file__))
    curr = file_dir
    for _ in range(5):
        candidates.append(curr)
        curr = os.path.dirname(curr)

    signaling_dir = ""
    sender_dir = ""

    for c in candidates:
        if not c or not os.path.isdir(c):
            continue
        s_candidate = os.path.join(c, "signaling")
        if not signaling_dir and os.path.isdir(s_candidate) and os.path.exists(os.path.join(s_candidate, "server.js")):
            signaling_dir = s_candidate

        send_candidate = os.path.join(c, "desktop_sender")
        if not sender_dir and os.path.isdir(send_candidate) and os.path.exists(os.path.join(send_candidate, "sender.py")):
            sender_dir = send_candidate

        if signaling_dir and sender_dir:
            break

    if not signaling_dir:
        signaling_dir = r"D:\mirrordroid\signaling"
    if not sender_dir:
        sender_dir = r"D:\mirrordroid\desktop_sender"

    return signaling_dir, sender_dir


def get_local_ip() -> str:
    """Detects live local LAN IPv4 address dynamically."""
    return get_primary_lan_ip()


def generate_qr_pixmap(data: str, target_size: int = 156) -> Optional[QPixmap]:
    """Renders a high-contrast QR code QPixmap if qrcode + Pillow are available."""
    if not PYSIDE_AVAILABLE or not HAS_QRCODE or not data:
        return None
    try:
        qr = qrcode.QRCode(border=2, box_size=6)
        qr.add_data(data)
        qr.make(fit=True)
        pil_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        w, h = pil_img.size
        raw = pil_img.tobytes("raw", "RGB")
        qimg = QImage(raw, w, h, w * 3, QImage.Format.Format_RGB888)
        return QPixmap.fromImage(qimg.copy()).scaled(
            target_size, target_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation
        )
    except Exception as e:
        logger.debug(f"QR render error: {e}")
        return None


def _resolve_app_icon_path() -> str:
    for candidate in [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets", "icon.png"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "_internal", "assets", "icon.png"),
    ]:
        if candidate and os.path.exists(candidate):
            return candidate
    return ""


REMOTE_STYLE = """
/* OSLink-Inspired Modern Remote Styling for MirrorDroid */
QDialog, QWidget {
    background-color: #FFFFFF;
    color: #1E293B;
    font-family: 'Plus Jakarta Sans', 'Segoe UI', 'Inter', -apple-system, sans-serif;
}
QFrame#oslinkHeaderBar {
    background: #4361EE;
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
    padding: 10px 16px;
}
QFrame#oslinkSidebar {
    background-color: #F8FAFC;
    border-right: 1px solid #E2E8F0;
    min-width: 195px;
    max-width: 210px;
}
QLabel#oslinkAvatar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8B5CF6, stop:1 #7C3AED);
    color: #FFFFFF;
    font-size: 24px;
    font-weight: 800;
    border-radius: 32px;
}
QLabel#oslinkProfileName {
    color: #1E293B;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#oslinkVipBadge {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FF5722, stop:1 #FF8A65);
    border: none;
    border-radius: 14px;
    color: #FFFFFF;
    font-size: 11.5px;
    font-weight: 700;
    padding: 5px 14px;
}
QPushButton#oslinkVipBadge:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F4511E, stop:1 #FF7043);
}
QPushButton#oslinkNavBtn {
    background-color: transparent;
    border: none;
    border-radius: 10px;
    color: #475569;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
    padding: 10px 16px;
}
QPushButton#oslinkNavBtn:hover {
    background-color: #F1F5F9;
    color: #1E293B;
}
QPushButton#oslinkNavBtn:checked {
    background-color: #EEF2FF;
    color: #4361EE;
    font-weight: 700;
    border-left: 3px solid #4361EE;
}
QLabel#oslinkVersion {
    color: #94A3B8;
    font-size: 11px;
    font-weight: 500;
}
QScrollArea#oslinkContentArea {
    background-color: #FFFFFF;
    border: none;
}
QWidget#oslinkPageContainer {
    background-color: #FFFFFF;
}
QFrame#oslinkDeviceCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
}
QFrame#oslinkDeviceCard:hover {
    background-color: #F0F7FF;
    border: 1px solid #93C5FD;
}
QFrame#oslinkAddCard {
    background-color: #FFFFFF;
    border: 1.5px dashed #CBD5E1;
    border-radius: 12px;
}
QFrame#oslinkAddCard:hover {
    border-color: #4361EE;
    background-color: #F8FAFC;
}
QLabel#oslinkBadgeScreenMirror {
    background-color: #DCFCE7;
    color: #15803D;
    font-size: 10px;
    font-weight: 700;
    border-radius: 4px;
    padding: 2px 6px;
}
QLabel#oslinkBadgeCurrent {
    background-color: #FEF3C7;
    color: #B45309;
    font-size: 10px;
    font-weight: 700;
    border-radius: 4px;
    padding: 2px 6px;
}
QFrame#oslinkSleepWarning {
    background-color: #FFFBEB;
    border: 1px solid #FDE68A;
    border-radius: 8px;
    padding: 10px 14px;
}
QLabel#oslinkSleepText {
    color: #92400E;
    font-size: 12.5px;
    font-weight: 500;
}
QPushButton#oslinkSleepLink {
    background: transparent;
    border: none;
    color: #EA580C;
    font-size: 12.5px;
    font-weight: 700;
    text-decoration: underline;
    padding: 0px;
}
QPushButton#oslinkSleepLink:hover {
    color: #C2410C;
}
QFrame#statusHeroStrip {
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 12px 16px;
}
QFrame#card {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 16px;
}
QFrame#qrShowcasePod {
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 12px;
}
QFrame#banner_active {
    background: #FFF1F2;
    border: 1.5px solid #F43F5E;
    border-radius: 14px;
    padding: 12px 16px;
}
QLineEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    color: #1E293B;
    padding: 8px 12px;
    font-size: 12.5px;
}
QLineEdit:focus {
    border: 1.5px solid #4361EE;
    background-color: #FFFFFF;
}
QPushButton {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    color: #1E293B;
    padding: 8px 16px;
    font-size: 12.5px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #E2E8F0;
    border-color: #94A3B8;
}
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #059669, stop:1 #10B981);
    border: 1px solid #059669;
    border-radius: 10px;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #34D399);
}
QPushButton#danger {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #E11D48, stop:1 #F43F5E);
    border: 1px solid #E11D48;
    border-radius: 10px;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton#danger:disabled {
    background-color: #F1F5F9;
    border-color: #CBD5E1;
    color: #94A3B8;
}
QPushButton#google {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4361EE, stop:1 #3B82F6);
    border: 1px solid #3B82F6;
    border-radius: 10px;
    color: #FFFFFF;
    font-weight: 700;
}
QCheckBox {
    color: #334155;
    spacing: 8px;
    font-size: 12.5px;
    font-weight: 500;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1.5px solid #94A3B8;
    background-color: #FFFFFF;
}
QCheckBox::indicator:hover {
    border-color: #4361EE;
}
QCheckBox::indicator:checked {
    background-color: #4361EE;
    border-color: #4361EE;
}
QMessageBox {
    background-color: #FFFFFF;
    color: #1E293B;
}
QMessageBox QLabel {
    color: #1E293B;
    font-size: 13px;
}
QLabel {
    color: #334155;
    background: transparent;
}
"""


RENDEZVOUS_NTFY_SERVERS = (
    "https://ntfy.adminforge.de",
    "https://ntfy.tedomum.fr",
    "https://ntfy.sh",
    "https://ntfy.envs.net",
)


class RemotePcDialog(QDialog if PYSIDE_AVAILABLE else object):
    """
    Manager dialog for transmitting laptop screen to smartphone with Google OIDC,
    presence heartbeats, incoming pairing approval, and emergency stop.
    Can run standalone, embedded in UnifiedWorkspaceWindow, or silently in background tray mode.
    """
    if PYSIDE_AVAILABLE:
        presence_status_changed = Signal(bool, str)

    def __init__(self, parent=None, embedded: bool = False, auto_start: bool = False, background_mode: bool = False):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required for RemotePcDialog")
        super().__init__(parent)

        self.embedded = embedded
        self.auto_start = auto_start
        self.background_mode = background_mode

        self.settings_manager = SettingsManager()
        self.auth_manager = GoogleAuthManager()
        self.tunnel_manager = TunnelManager()
        self.local_ip = get_local_ip()
        self._remote_device_id, self._remote_pair_key = self.settings_manager.get_or_create_remote_identity()
        self._global_url: Optional[str] = None
        self._last_qr_url: str = ""
        self._processing_request_ids: set = set()
        self._startup_done = False

        self._sender_proc: Optional[subprocess.Popen] = None
        self._signaling_proc: Optional[subprocess.Popen] = None
        self._active_session_id: Optional[str] = None
        self._active_permission: str = "view"

        # Polling & Heartbeat Timers
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.timeout.connect(self._send_presence_heartbeat)

        self._pair_poll_timer = QTimer(self)
        self._pair_poll_timer.timeout.connect(self._check_pending_pair_requests)

        # Auto-refresh LAN IP so Wi-Fi switches update links & QR immediately
        self._net_refresh_timer = QTimer(self)
        self._net_refresh_timer.timeout.connect(self._refresh_network_state)
        self._net_refresh_timer.start(4000)

        if self.embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setMinimumSize(620, 480)
        else:
            self.setWindowTitle("MirrorDroid · Akses Jarak Jauh & Transmisi Layar")
            self.setMinimumSize(720, 640)
            self.resize(740, 670)
        self.setStyleSheet(REMOTE_STYLE)

        self._init_ui()
        self._load_permanent_settings_ui()

        # Always restore saved authenticated Google session immediately
        self.auth_manager.restore_saved_session(self._get_api_base())

        self._update_auth_ui()
        self._refresh_trusted_devices_ui()
        self._refresh_connection_guide()

        if self.auto_start or self.background_mode:
            QTimer.singleShot(150, self, self._apply_startup_automation)

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setSpacing(0)
        root_layout.setContentsMargins(0, 0, 0, 0)

        # Top Bar (matching OSLink top header: Blue bar with logo, title, and "Download OSLink APP" / APK button)
        header_bar = QFrame(self)
        header_bar.setObjectName("oslinkHeaderBar")
        hb_layout = QHBoxLayout(header_bar)
        hb_layout.setContentsMargins(18, 8, 18, 8)
        hb_layout.setSpacing(12)

        self.hero_emblem = QLabel()
        self.hero_emblem.setFixedSize(24, 24)
        icon_file = _resolve_app_icon_path()
        if icon_file:
            self.hero_emblem.setPixmap(QPixmap(icon_file).scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        hb_layout.addWidget(self.hero_emblem)

        lbl_app_title = QLabel("MirrorDroid Remote (OSLink Mode)")
        lbl_app_title.setStyleSheet("font-size: 15px; font-weight: 800; color: #FFFFFF;")
        hb_layout.addWidget(lbl_app_title)

        hb_layout.addStretch()

        btn_dl_app = QPushButton("📱 Download MirrorDroid Mobile (APK)")
        btn_dl_app.setStyleSheet(
            "background-color: #FFFFFF; color: #4361EE; font-size: 12px; font-weight: 700; border-radius: 8px; padding: 6px 14px; border: none;"
        )
        btn_dl_app.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dl_app.clicked.connect(self._download_or_copy_apk)
        hb_layout.addWidget(btn_dl_app)

        btn_copy_hp = QPushButton("⎘ Salin Link HP")
        btn_copy_hp.setStyleSheet(
            "background-color: rgba(255, 255, 255, 0.2); color: #FFFFFF; font-size: 12px; font-weight: 700; border-radius: 8px; padding: 6px 14px; border: 1px solid rgba(255, 255, 255, 0.35);"
        )
        btn_copy_hp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_hp.clicked.connect(self._copy_link)
        hb_layout.addWidget(btn_copy_hp)

        root_layout.addWidget(header_bar)

        # Main Body Splitter Layout (Left Sidebar + Right Content)
        body_widget = QWidget(self)
        body_layout = QHBoxLayout(body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # --- LEFT SIDEBAR (OSLink navigation) ---
        sidebar = QFrame(body_widget)
        sidebar.setObjectName("oslinkSidebar")
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 20, 12, 16)
        sb_layout.setSpacing(10)

        # User profile area: Circle avatar "A", Name "Abzaa", Button "Get VIP/SVIP"
        profile_col = QVBoxLayout()
        profile_col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        profile_col.setSpacing(8)

        self.lbl_avatar = QLabel("A")
        self.lbl_avatar.setObjectName("oslinkAvatar")
        self.lbl_avatar.setFixedSize(64, 64)
        self.lbl_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_profile_name = QLabel("Abzaa")
        self.lbl_profile_name.setObjectName("oslinkProfileName")
        self.lbl_profile_name.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_vip_badge = QPushButton("Get VIP/SVIP")
        self.btn_vip_badge.setObjectName("oslinkVipBadge")
        self.btn_vip_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_vip_badge.clicked.connect(lambda: self._switch_nav_page(3))

        profile_col.addWidget(self.lbl_avatar, 0, Qt.AlignmentFlag.AlignCenter)
        profile_col.addWidget(self.lbl_profile_name, 0, Qt.AlignmentFlag.AlignCenter)
        profile_col.addWidget(self.btn_vip_badge, 0, Qt.AlignmentFlag.AlignCenter)
        sb_layout.addLayout(profile_col)
        sb_layout.addSpacing(18)

        # Nav Buttons (Exclusive Group)
        self.nav_button_group = QButtonGroup(self)
        self.nav_button_group.setExclusive(True)

        self.btn_nav_devices = QPushButton("📁  My devices")
        self.btn_nav_devices.setObjectName("oslinkNavBtn")
        self.btn_nav_devices.setCheckable(True)
        self.btn_nav_devices.setChecked(True)
        self.btn_nav_devices.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_devices.clicked.connect(lambda: self._switch_nav_page(0))

        self.btn_nav_connected = QPushButton("📈  Connected")
        self.btn_nav_connected.setObjectName("oslinkNavBtn")
        self.btn_nav_connected.setCheckable(True)
        self.btn_nav_connected.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_connected.clicked.connect(lambda: self._switch_nav_page(1))

        self.btn_nav_security = QPushButton("🛡️  Security")
        self.btn_nav_security.setObjectName("oslinkNavBtn")
        self.btn_nav_security.setCheckable(True)
        self.btn_nav_security.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_security.clicked.connect(lambda: self._switch_nav_page(2))

        self.btn_nav_settings = QPushButton("⚙️  Settings")
        self.btn_nav_settings.setObjectName("oslinkNavBtn")
        self.btn_nav_settings.setCheckable(True)
        self.btn_nav_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_settings.clicked.connect(lambda: self._switch_nav_page(3))

        self.nav_button_group.addButton(self.btn_nav_devices, 0)
        self.nav_button_group.addButton(self.btn_nav_connected, 1)
        self.nav_button_group.addButton(self.btn_nav_security, 2)
        self.nav_button_group.addButton(self.btn_nav_settings, 3)

        sb_layout.addWidget(self.btn_nav_devices)
        sb_layout.addWidget(self.btn_nav_connected)
        sb_layout.addWidget(self.btn_nav_security)
        sb_layout.addWidget(self.btn_nav_settings)
        sb_layout.addStretch()

        self.lbl_oslink_version = QLabel("V1.3.29.5")
        self.lbl_oslink_version.setObjectName("oslinkVersion")
        self.lbl_oslink_version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_layout.addWidget(self.lbl_oslink_version)

        body_layout.addWidget(sidebar)

        # --- RIGHT CONTENT STACK (Pages 0..3) ---
        self.stack = QStackedWidget(body_widget)
        self.tabs = self.stack  # Backwards compatibility shim

        # PAGE 0: "My devices" (Matching OSLink exactly!)
        page_devices = self._build_oslink_my_devices_page()
        self.stack.addWidget(page_devices)

        # PAGE 1: "Connected" (Live streaming stats & controls)
        page_connected = self._build_connected_page()
        self.stack.addWidget(page_connected)

        # PAGE 2: "Security" (Trusted devices & auto-approve Google)
        page_security = self._build_security_page()
        self.stack.addWidget(page_security)

        # PAGE 3: "Settings" (Google Auth, Permanent Link, System startup)
        page_settings = self._build_settings_page()
        self.stack.addWidget(page_settings)

        body_layout.addWidget(self.stack, 1)
        root_layout.addWidget(body_widget, 1)

        # Footer (if not embedded)
        if not self.embedded:
            footer = QFrame(self)
            footer.setStyleSheet("background:#F8FAFC; border-top:1px solid #E2E8F0; padding:8px 16px;")
            f_layout = QHBoxLayout(footer)
            f_layout.setContentsMargins(0, 0, 0, 0)
            btn_close = QPushButton("Tutup")
            btn_close.clicked.connect(self.close)
            f_layout.addStretch()
            f_layout.addWidget(btn_close)
            root_layout.addWidget(footer)

    def _switch_nav_page(self, index: int):
        self.stack.setCurrentIndex(index)
        btn = self.nav_button_group.button(index)
        if btn and not btn.isChecked():
            btn.setChecked(True)

    def _build_oslink_my_devices_page(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(20)

        # Section 1: Phone connected (1)
        lbl_phone_sec = QLabel("Phone connected (1)")
        lbl_phone_sec.setStyleSheet("font-size: 15px; font-weight: 700; color: #334155;")
        layout.addWidget(lbl_phone_sec)

        phone_row = QHBoxLayout()
        phone_row.setSpacing(16)

        # Card 1: Infinix HOT 10S
        card_phone = QFrame()
        card_phone.setObjectName("oslinkDeviceCard")
        card_phone.setFixedSize(185, 130)
        card_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        card_phone_layout = QVBoxLayout(card_phone)
        card_phone_layout.setContentsMargins(12, 10, 12, 10)
        card_phone_layout.setSpacing(4)

        cp_top = QHBoxLayout()
        cp_top.addStretch()
        badge_phone = QLabel("Screen mirror")
        badge_phone.setObjectName("oslinkBadgeScreenMirror")
        cp_top.addWidget(badge_phone)
        card_phone_layout.addLayout(cp_top)

        lbl_p_icon = QLabel("📱")
        lbl_p_icon.setStyleSheet("font-size: 32px;")
        lbl_p_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_phone_layout.addWidget(lbl_p_icon)

        lbl_p_name = QLabel("Infinix HOT 10S")
        lbl_p_name.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        lbl_p_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_phone_layout.addWidget(lbl_p_name)
        card_phone.mousePressEvent = lambda e: self._switch_nav_page(1)
        phone_row.addWidget(card_phone)

        # Card 2: + Connect a new phone
        card_add_phone = QFrame()
        card_add_phone.setObjectName("oslinkAddCard")
        card_add_phone.setFixedSize(185, 130)
        card_add_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_layout = QVBoxLayout(card_add_phone)
        cap_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap_layout.setSpacing(6)

        lbl_plus1 = QLabel("+")
        lbl_plus1.setStyleSheet("font-size: 28px; color: #64748B; font-weight: 300;")
        lbl_plus1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_plus1_text = QLabel("Connect a new phone")
        lbl_plus1_text.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 600;")
        lbl_plus1_text.setAlignment(Qt.AlignmentFlag.AlignCenter)

        cap_layout.addWidget(lbl_plus1)
        cap_layout.addWidget(lbl_plus1_text)
        card_add_phone.mousePressEvent = lambda e: self._show_connect_phone_dialog()
        phone_row.addWidget(card_add_phone)
        phone_row.addStretch()
        layout.addLayout(phone_row)

        # Section 2: Computer connected (1)
        lbl_pc_sec = QLabel("Computer connected (1)")
        lbl_pc_sec.setStyleSheet("font-size: 15px; font-weight: 700; color: #334155; margin-top: 6px;")
        layout.addWidget(lbl_pc_sec)

        pc_row = QHBoxLayout()
        pc_row.setSpacing(16)

        # Card 1: DESKTOP-06ME0BL
        card_pc = QFrame()
        card_pc.setObjectName("oslinkDeviceCard")
        card_pc.setFixedSize(185, 130)
        card_pc_layout = QVBoxLayout(card_pc)
        card_pc_layout.setContentsMargins(12, 10, 12, 10)
        card_pc_layout.setSpacing(4)

        cpc_top = QHBoxLayout()
        cpc_top.addStretch()
        badge_pc = QLabel("Current")
        badge_pc.setObjectName("oslinkBadgeCurrent")
        cpc_top.addWidget(badge_pc)
        card_pc_layout.addLayout(cpc_top)

        lbl_pc_icon = QLabel("🖥️")
        lbl_pc_icon.setStyleSheet("font-size: 32px;")
        lbl_pc_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_pc_layout.addWidget(lbl_pc_icon)

        hostname = socket.gethostname() or "DESKTOP-06ME0BL"
        self.lbl_oslink_comp_name = QLabel(hostname)
        self.lbl_oslink_comp_name.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        self.lbl_oslink_comp_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_pc_layout.addWidget(self.lbl_oslink_comp_name)
        pc_row.addWidget(card_pc)

        # Card 2: + Connect a new PC
        card_add_pc = QFrame()
        card_add_pc.setObjectName("oslinkAddCard")
        card_add_pc.setFixedSize(185, 130)
        card_add_pc.setCursor(Qt.CursorShape.PointingHandCursor)
        capc_layout = QVBoxLayout(card_add_pc)
        capc_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        capc_layout.setSpacing(6)

        lbl_plus2 = QLabel("+")
        lbl_plus2.setStyleSheet("font-size: 28px; color: #64748B; font-weight: 300;")
        lbl_plus2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_plus2_text = QLabel("Connect a new PC")
        lbl_plus2_text.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 600;")
        lbl_plus2_text.setAlignment(Qt.AlignmentFlag.AlignCenter)

        capc_layout.addWidget(lbl_plus2)
        capc_layout.addWidget(lbl_plus2_text)
        card_add_pc.mousePressEvent = lambda e: self._show_connect_pc_dialog()
        pc_row.addWidget(card_add_pc)
        pc_row.addStretch()
        layout.addLayout(pc_row)

        layout.addStretch()

        # Bottom alert: "Sleep mode will interrupt remote control click to set"
        sleep_box = QFrame()
        sleep_box.setObjectName("oslinkSleepWarning")
        sb_row = QHBoxLayout(sleep_box)
        sb_row.setContentsMargins(14, 10, 14, 10)
        sb_row.setSpacing(6)

        self.lbl_sleep_warning = QLabel("Sleep mode will interrupt remote control ")
        self.lbl_sleep_warning.setObjectName("oslinkSleepText")

        btn_sleep_set = QPushButton("click to set")
        btn_sleep_set.setObjectName("oslinkSleepLink")
        btn_sleep_set.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sleep_set.clicked.connect(self._toggle_sleep_prevention)

        sb_row.addWidget(self.lbl_sleep_warning)
        sb_row.addWidget(btn_sleep_set)
        sb_row.addStretch()
        layout.addWidget(sleep_box)

        return container

    def _build_connected_page(self) -> QWidget:
        container = QWidget()
        tx_layout = QVBoxLayout(container)
        tx_layout.setContentsMargins(24, 20, 24, 20)
        tx_layout.setSpacing(14)

        # Persistent Streaming Banner (Hidden by default, shown during active streaming)
        self.banner_streaming = QFrame()
        self.banner_streaming.setObjectName("banner_active")
        self.banner_streaming.setVisible(False)
        b_layout = QHBoxLayout(self.banner_streaming)
        b_layout.setContentsMargins(12, 10, 12, 10)

        self.lbl_banner_text = QLabel("● TRANSMISI AKTIF: Layar Laptop Sedang Di-stream ke HP (Mode: Lihat Saja)")
        self.lbl_banner_text.setStyleSheet("font-size: 13px; font-weight: 700; color: #E11D48;")

        btn_emergency_stop = QPushButton("■ Hentikan Sesi Segera")
        btn_emergency_stop.setObjectName("danger")
        btn_emergency_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_emergency_stop.clicked.connect(self._stop_transmission)

        b_layout.addWidget(self.lbl_banner_text, 1)
        b_layout.addWidget(btn_emergency_stop)
        tx_layout.addWidget(self.banner_streaming)

        # Status Hero Strip
        card_status = QFrame()
        card_status.setObjectName("statusHeroStrip")
        c_layout = QVBoxLayout(card_status)
        c_layout.setSpacing(4)
        self.lbl_status = QLabel("● Status Transmisi: Tidak Aktif")
        self.lbl_status.setStyleSheet("font-size: 14px; font-weight: 700; color: #475569;")
        self.lbl_details = QLabel("Tekan 'Mulai Transmisi' atau aktifkan Kehadiran Online agar smartphone dapat terhubung.")
        self.lbl_details.setStyleSheet("font-size: 12.5px; color: #64748B;")
        c_layout.addWidget(self.lbl_status)
        c_layout.addWidget(self.lbl_details)
        tx_layout.addWidget(card_status)

        # Device Presence + QR + Global Mode Card
        card_presence = QFrame()
        card_presence.setObjectName("card")
        pr_outer = QHBoxLayout(card_presence)
        pr_outer.setSpacing(18)

        pr_layout = QVBoxLayout()
        pr_layout.setSpacing(7)
        lbl_pr_title = QLabel("KEHADIRAN & KONEKSI CEPAT (AUTO WI-FI / GLOBAL)")
        lbl_pr_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #4361EE; letter-spacing: 0.9px;")

        self.lbl_presence_status = QLabel("○ Kehadiran: Offline (Belum Terlihat di HP)")
        self.lbl_presence_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #64748B;")
        self.lbl_presence_guide = QLabel("Klik tombol hijau atau aktifkan Mode Global agar HP langsung terhubung tanpa setting IP.")
        self.lbl_presence_guide.setStyleSheet("font-size: 12.5px; color: #475569;")
        self.lbl_presence_guide.setWordWrap(True)
        self.lbl_presence_guide.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        dev_id_layout = QHBoxLayout()
        lbl_dev_id = QLabel("Nama / ID Laptop:")
        lbl_dev_id.setStyleSheet("font-size: 12.5px; color: #475569; font-weight: 600;")
        self.input_device_id = QLineEdit()
        self.input_device_id.setText(self._remote_device_id)
        dev_id_layout.addWidget(lbl_dev_id)
        dev_id_layout.addWidget(self.input_device_id, 1)

        self.chk_online_presence = QCheckBox("Aktifkan Kehadiran Online (Wi-Fi / LAN Otomatis)")
        self.chk_online_presence.setChecked(False)
        self.chk_online_presence.toggled.connect(self._toggle_presence)

        self.chk_global_tunnel = QCheckBox("◈ Aktifkan Akses Global (Internet / Beda Wi-Fi / Kuota 4G)")
        self.chk_global_tunnel.setChecked(False)
        self.chk_global_tunnel.setStyleSheet("color: #0284C7; font-weight: 600;")
        self.chk_global_tunnel.toggled.connect(self._toggle_global_tunnel)

        self.btn_toggle_presence = QPushButton("✦ Aktifkan Kehadiran Online (1-Klik)")
        self.btn_toggle_presence.setObjectName("primary")
        self.btn_toggle_presence.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_presence.setStyleSheet("font-size: 13.5px; padding: 10px 16px; font-weight: 700; border-radius: 10px;")
        self.btn_toggle_presence.clicked.connect(lambda: self.chk_online_presence.setChecked(not self.chk_online_presence.isChecked()))

        self.chk_auto_online = QCheckBox("Otomatis aktifkan Kehadiran Online saat MirrorDroid dibuka")
        self.chk_auto_online.setStyleSheet("font-size: 11.5px; color: #64748B;")
        self.chk_auto_online.toggled.connect(self._on_auto_online_toggled)

        self.chk_windows_startup = QCheckBox("Jalankan otomatis di Background (System Tray) saat Windows nyala")
        self.chk_windows_startup.setStyleSheet("font-size: 11.5px; color: #059669; font-weight: 600;")
        self.chk_windows_startup.toggled.connect(self._on_windows_startup_toggled)

        pr_layout.addWidget(lbl_pr_title)
        pr_layout.addWidget(self.lbl_presence_status)
        pr_layout.addWidget(self.lbl_presence_guide)
        pr_layout.addSpacing(4)
        pr_layout.addLayout(dev_id_layout)
        pr_layout.addWidget(self.chk_online_presence)
        pr_layout.addWidget(self.chk_global_tunnel)
        pr_layout.addWidget(self.btn_toggle_presence)
        pr_layout.addWidget(self.chk_auto_online)
        pr_layout.addWidget(self.chk_windows_startup)

        # Right column: Soft-Contoured QR Showcase Pod
        qr_box = QFrame()
        qr_box.setObjectName("qrShowcasePod")
        qr_box.setFixedWidth(192)
        qr_vlayout = QVBoxLayout(qr_box)
        qr_vlayout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_vlayout.setSpacing(8)

        self.lbl_qr_image = QLabel("QR Siap")
        self.lbl_qr_image.setFixedSize(160, 160)
        self.lbl_qr_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr_image.setStyleSheet("background-color: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 12px; padding: 6px; font-weight: 700;")

        self.lbl_qr_caption = QLabel("Scan dari Kamera HP")
        self.lbl_qr_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr_caption.setStyleSheet("font-size: 11.5px; font-weight: 600; color: #64748B; border: none; background: transparent;")

        qr_vlayout.addWidget(self.lbl_qr_image)
        qr_vlayout.addWidget(self.lbl_qr_caption)

        pr_outer.addLayout(pr_layout, 1)
        pr_outer.addWidget(qr_box)
        tx_layout.addWidget(card_presence)

        # Start / Stop Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        self.btn_start_tx = QPushButton("▸ Mulai Transmisi Manual")
        self.btn_start_tx.setObjectName("primary")
        self.btn_start_tx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_tx.clicked.connect(self._start_transmission)

        self.btn_stop_tx = QPushButton("■ Hentikan")
        self.btn_stop_tx.setObjectName("danger")
        self.btn_stop_tx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_tx.setEnabled(False)
        self.btn_stop_tx.clicked.connect(self._stop_transmission)

        self.btn_copy_phone_link = QPushButton("⎘ Salin Link Web HP")
        self.btn_copy_phone_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_phone_link.clicked.connect(self._copy_link)

        btn_layout.addWidget(self.btn_start_tx)
        btn_layout.addWidget(self.btn_stop_tx)
        btn_layout.addWidget(self.btn_copy_phone_link)
        tx_layout.addLayout(btn_layout)
        tx_layout.addStretch()

        return container

    def _build_security_page(self) -> QWidget:
        container = QWidget()
        perm_layout = QVBoxLayout(container)
        perm_layout.setContentsMargins(24, 20, 24, 20)
        perm_layout.setSpacing(14)

        card_trusted = QFrame()
        card_trusted.setObjectName("card")
        tr_layout = QVBoxLayout(card_trusted)
        lbl_tr_title = QLabel("✔ PERANGKAT HP TERPERCAYA (OTOMATIS TERHUBUNG TANPA KONFIRMASI ULANG)")
        lbl_tr_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #059669; letter-spacing: 0.9px;")

        self.chk_auto_approve_google = QCheckBox(
            "Otomatis izinkan HP tanpa konfirmasi 2x jika login dengan Akun Google yang sama"
        )
        self.chk_auto_approve_google.setStyleSheet("font-size: 12.5px; color: #0284C7; font-weight: 600;")
        self.chk_auto_approve_google.toggled.connect(self._on_auto_approve_google_toggled)

        self.list_trusted_devices = QListWidget()
        self.list_trusted_devices.setStyleSheet("background:#FFFFFF; border:1px solid #CBD5E1; border-radius:10px; color:#1E293B; padding:6px;")
        self.list_trusted_devices.setMaximumHeight(140)

        tr_btn_row = QHBoxLayout()
        self.btn_revoke_trusted = QPushButton("✕ Hapus Izin Perangkat Dipilih")
        self.btn_revoke_trusted.setObjectName("danger")
        self.btn_revoke_trusted.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_revoke_trusted.clicked.connect(self._revoke_selected_trusted_device)
        tr_btn_row.addStretch()
        tr_btn_row.addWidget(self.btn_revoke_trusted)

        tr_layout.addWidget(lbl_tr_title)
        tr_layout.addWidget(self.chk_auto_approve_google)
        tr_layout.addWidget(self.list_trusted_devices)
        tr_layout.addLayout(tr_btn_row)
        perm_layout.addWidget(card_trusted)

        # Security Info Card
        card_sec_info = QFrame()
        card_sec_info.setObjectName("card")
        si_layout = QVBoxLayout(card_sec_info)
        lbl_si_title = QLabel("KEAMANAN KONEKSI & ENKRIPSI")
        lbl_si_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #4361EE; letter-spacing: 0.9px;")
        lbl_si_text = QLabel(
            "• Setiap transmisi layar dilindungi enkripsi end-to-end WebRTC DTLS / SRTP berstandar industri.\n"
            "• Permintaan sambungan dari HP baru wajib disetujui di laptop kecuali Akun Google sama atau perangkat telah dipercaya.\n"
            "• Token login Google diverifikasi langsung ke server Google (PKCE) tanpa penyimpanan sandi lokal."
        )
        lbl_si_text.setStyleSheet("font-size: 12px; color: #475569; line-height: 1.6;")
        lbl_si_text.setWordWrap(True)
        si_layout.addWidget(lbl_si_title)
        si_layout.addWidget(lbl_si_text)
        perm_layout.addWidget(card_sec_info)
        perm_layout.addStretch()

        return container

    def _build_settings_page(self) -> QWidget:
        container = QWidget()
        auth_layout = QVBoxLayout(container)
        auth_layout.setContentsMargins(24, 20, 24, 20)
        auth_layout.setSpacing(14)

        # Card 1: Akun Google
        card_google = QFrame()
        card_google.setObjectName("card")
        g_layout = QVBoxLayout(card_google)

        lbl_g_title = QLabel("AKUN GOOGLE TERHUBUNG (OFFICIAL OIDC)")
        lbl_g_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #4361EE; letter-spacing: 0.9px;")
        lbl_g_desc = QLabel(
            "Menggunakan protokol resmi Google OAuth 2.0 PKCE. Hanya perangkat yang login\n"
            "dengan akun Google yang sama yang dapat menemukan dan meminta koneksi ke laptop ini."
        )
        lbl_g_desc.setStyleSheet("font-size: 12px; color: #64748B;")

        self.lbl_google_status = QLabel("● Status Akun: Belum Login")
        self.lbl_google_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #B45309;")

        self.lbl_user_info = QLabel("Silakan login dengan Google untuk mengaktifkan akses jarak jauh.")
        self.lbl_user_info.setStyleSheet("font-size: 12.5px; color: #64748B;")

        g_btn_layout = QHBoxLayout()
        g_btn_layout.setSpacing(10)
        self.btn_login_google = QPushButton("◈ Login dengan Google (Browser)")
        self.btn_login_google.setObjectName("google")
        self.btn_login_google.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_login_google.clicked.connect(self._login_google)

        self.btn_dev_auth = QPushButton("⚙ Dev Auth (Lokal)")
        self.btn_dev_auth.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dev_auth.clicked.connect(self._login_dev)

        self.btn_logout = QPushButton("Sign Out")
        self.btn_logout.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_logout.setEnabled(False)
        self.btn_logout.clicked.connect(self._logout)

        g_btn_layout.addWidget(self.btn_login_google)
        g_btn_layout.addWidget(self.btn_dev_auth)
        g_btn_layout.addWidget(self.btn_logout)

        g_layout.addWidget(lbl_g_title)
        g_layout.addWidget(lbl_g_desc)
        g_layout.addSpacing(4)
        g_layout.addWidget(self.lbl_google_status)
        g_layout.addWidget(self.lbl_user_info)
        g_layout.addSpacing(6)
        g_layout.addLayout(g_btn_layout)

        self.btn_google_bridge = QPushButton("✦ Buat Kode 6-Angka Google untuk Browser HP")
        self.btn_google_bridge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_google_bridge.setEnabled(False)
        self.btn_google_bridge.clicked.connect(self._create_google_bridge_code)
        self.lbl_bridge_code = QLabel("")
        self.lbl_bridge_code.setStyleSheet("font-size: 13px; font-weight: 700; color: #0284C7;")
        self.lbl_bridge_code.setWordWrap(True)
        g_layout.addWidget(self.btn_google_bridge)
        g_layout.addWidget(self.lbl_bridge_code)
        auth_layout.addWidget(card_google)

        # Card 2: 1 Link Permanen
        card_perm = QFrame()
        card_perm.setObjectName("card")
        cp_layout = QVBoxLayout(card_perm)
        lbl_cp_title = QLabel("◈ SETUP 1 LINK PERMANEN PER KOMPUTER")
        lbl_cp_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #4361EE; letter-spacing: 0.9px;")
        lbl_cp_desc = QLabel(
            "Atur sekali saja per komputer agar link tidak pernah berubah meski ganti Wi-Fi atau restart.\n"
            "Bisa memakai Cloud Relay gratis (Render/Railway/VPS) atau Cloudflare Tunnel Permanen."
        )
        lbl_cp_desc.setStyleSheet("font-size: 12px; color: #64748B;")
        lbl_cp_desc.setWordWrap(True)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Metode Link:"))
        self.combo_access_mode = QComboBox()
        self.combo_access_mode.addItem("Wi-Fi / Tunnel Cepat Otomatis", "lan")
        self.combo_access_mode.addItem("Google Cloud Run / Server Cloud Tetap (Free Tier)", "permanent_url")
        self.combo_access_mode.addItem("Cloudflare Tunnel Permanen (Token)", "cloudflare_token")
        self.combo_access_mode.setStyleSheet("background:#FFFFFF; border:1px solid #CBD5E1; padding:6px 10px; border-radius:8px; color:#1E293B;")
        self.combo_access_mode.currentIndexChanged.connect(self._on_access_mode_changed)
        mode_row.addWidget(self.combo_access_mode, 1)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("URL / Domain Tetap:"))
        self.input_static_url = QLineEdit()
        self.input_static_url.setPlaceholderText("Contoh: https://mirrordroid-server-xxxx.a.run.app")
        url_row.addWidget(self.input_static_url, 1)

        tok_row = QHBoxLayout()
        tok_row.addWidget(QLabel("Cloudflare Token:"))
        self.input_tunnel_token = QLineEdit()
        self.input_tunnel_token.setPlaceholderText("Opsional · khusus mode Cloudflare Tunnel Permanen")
        self.input_tunnel_token.setEchoMode(QLineEdit.EchoMode.Password)
        tok_row.addWidget(self.input_tunnel_token, 1)

        fb_row = QHBoxLayout()
        fb_row.addWidget(QLabel("Firebase RTDB (Opsional):"))
        self.input_firebase_url = QLineEdit()
        self.input_firebase_url.setPlaceholderText("https://<project-id>-default-rtdb.firebaseio.com")
        fb_row.addWidget(self.input_firebase_url, 1)

        perm_btn_row = QHBoxLayout()
        perm_btn_row.setSpacing(10)
        self.btn_save_perm = QPushButton("✔ Simpan Setup Permanen")
        self.btn_save_perm.setObjectName("primary")
        self.btn_save_perm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_perm.clicked.connect(self._save_permanent_setup)
        self.btn_copy_perm = QPushButton("⎘ Salin 1 Link Permanen")
        self.btn_copy_perm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_perm.clicked.connect(self._copy_link)
        perm_btn_row.addWidget(self.btn_save_perm)
        perm_btn_row.addWidget(self.btn_copy_perm)

        cp_layout.addWidget(lbl_cp_title)
        cp_layout.addWidget(lbl_cp_desc)
        cp_layout.addLayout(mode_row)
        cp_layout.addLayout(url_row)
        cp_layout.addLayout(tok_row)
        cp_layout.addLayout(fb_row)
        cp_layout.addLayout(perm_btn_row)
        auth_layout.addWidget(card_perm)

        # Card 3: Endpoint Configuration
        card_endpoint = QFrame()
        card_endpoint.setObjectName("card")
        e_layout = QVBoxLayout(card_endpoint)
        lbl_e_title = QLabel("SERVER SIGNALING & GOOGLE RELAY")
        lbl_e_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #4361EE; letter-spacing: 0.9px;")

        ep_row = QHBoxLayout()
        lbl_ep = QLabel("Signaling URL:")
        lbl_ep.setStyleSheet("font-size: 12px; color: #475569; font-weight: 600;")
        self.input_signaling_url = QLineEdit()
        self.input_signaling_url.setText("http://127.0.0.1:8080")
        ep_row.addWidget(lbl_ep)
        ep_row.addWidget(self.input_signaling_url, 1)

        self.lbl_google_stun_status = QLabel("● WebRTC ICE: Menggunakan 5 Server Google STUN Global (Latensi Rendah P2P)")
        self.lbl_google_stun_status.setStyleSheet("font-size: 11.5px; color: #059669; font-weight: 600;")

        self.lbl_turn_status = QLabel("● Relay Status: Google STUN Aktif · TURN Fallback Siap jika dikonfigurasi")
        self.lbl_turn_status.setStyleSheet("font-size: 11.5px; color: #64748B;")

        e_layout.addWidget(lbl_e_title)
        e_layout.addLayout(ep_row)
        e_layout.addWidget(self.lbl_google_stun_status)
        e_layout.addWidget(self.lbl_turn_status)
        auth_layout.addWidget(card_endpoint)
        auth_layout.addStretch()

        return container

    def _show_connect_phone_dialog(self):
        """Displays QR popup with instant connection code matching OSLink's Connect a new phone flow."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Connect a New Phone · MirrorDroid")
        dlg.setMinimumWidth(380)
        dlg.setStyleSheet(REMOTE_STYLE)
        l = QVBoxLayout(dlg)
        l.setSpacing(14)
        l.setContentsMargins(22, 22, 22, 22)

        header = QLabel("📱 Sambungkan Smartphone Baru")
        header.setStyleSheet("font-size: 16px; font-weight: 800; color: #1E293B;")
        desc = QLabel("Scan QR code ini dari kamera smartphone atau buka langsung di aplikasi MirrorDroid Mobile:")
        desc.setStyleSheet("font-size: 12px; color: #64748B;")
        desc.setWordWrap(True)
        l.addWidget(header)
        l.addWidget(desc)

        qr_box = QLabel()
        qr_box.setFixedSize(180, 180)
        qr_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_box.setStyleSheet("background:#FFFFFF; border:1px solid #CBD5E1; border-radius:12px;")
        share_url = self._get_share_url(auto_quick=True)
        pix = generate_qr_pixmap(share_url, 168)
        if pix:
            qr_box.setPixmap(pix)
        else:
            qr_box.setText("QR Siap")
        l.addWidget(qr_box, 0, Qt.AlignmentFlag.AlignCenter)

        url_edit = QLineEdit()
        url_edit.setReadOnly(True)
        url_edit.setText(share_url)
        url_edit.setStyleSheet("background:#F1F5F9; color:#1E293B; border:1px solid #CBD5E1; border-radius:8px; padding:6px;")
        l.addWidget(url_edit)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton("⎘ Salin Link")
        btn_copy.setObjectName("primary")
        btn_copy.clicked.connect(self._copy_link)
        btn_pin = QPushButton("🔑 Buat Kode 6-Digit Google")
        btn_pin.clicked.connect(self._create_google_bridge_code)
        btn_row.addWidget(btn_copy)
        btn_row.addWidget(btn_pin)
        l.addLayout(btn_row)

        btn_close = QPushButton("Tutup")
        btn_close.clicked.connect(dlg.accept)
        l.addWidget(btn_close)
        dlg.exec()

    def _show_connect_pc_dialog(self):
        """Displays multi-PC setup instructions matching OSLink."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Connect a New PC · MirrorDroid")
        dlg.setMinimumWidth(380)
        dlg.setStyleSheet(REMOTE_STYLE)
        l = QVBoxLayout(dlg)
        l.setSpacing(14)
        l.setContentsMargins(22, 22, 22, 22)

        header = QLabel("🖥️ Sambungkan Komputer Baru")
        header.setStyleSheet("font-size: 16px; font-weight: 800; color: #1E293B;")
        desc = QLabel(
            "Untuk menambahkan komputer lain ke akun Anda:\n\n"
            "1. Buka MirrorDroid di komputer kedua Anda.\n"
            "2. Pada tab 'Settings', login dengan Akun Google yang sama.\n"
            "3. Aktifkan Kehadiran Online & Mode Global.\n"
            "4. Smartphone Anda akan otomatis menampilkan kedua komputer dalam daftar 'Computer connected'!"
        )
        desc.setStyleSheet("font-size: 12.5px; color: #475569; line-height: 1.6;")
        desc.setWordWrap(True)
        l.addWidget(header)
        l.addWidget(desc)

        btn_close = QPushButton("Mengerti")
        btn_close.setObjectName("primary")
        btn_close.clicked.connect(dlg.accept)
        l.addWidget(btn_close)
        dlg.exec()

    def _toggle_sleep_prevention(self):
        """Toggles Windows keep-awake prevention matching OSLink's sleep mode alert."""
        self._sleep_prevention_active = not getattr(self, "_sleep_prevention_active", False)
        set_sleep_prevention(self._sleep_prevention_active)
        if self._sleep_prevention_active:
            self.lbl_sleep_warning.setText("Sleep mode dinonaktifkan (Komputer tetap menyala saat transmisi) ")
            QMessageBox.information(
                self,
                "Sleep Mode Dinonaktifkan",
                "Laptop akan tetap menyala dan dicegah tidur (sleep) selama transmisi aktif agar smartphone selalu dapat terhubung kapan saja.",
            )
        else:
            self.lbl_sleep_warning.setText("Sleep mode will interrupt remote control ")
            QMessageBox.information(
                self,
                "Pengaturan Standar",
                "Pengaturan sleep mode Windows dikembalikan ke standar sistem.",
            )

    def _download_or_copy_apk(self):
        apk_candidates = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "MirrorDroidMobile.apk"),
            os.path.join(getattr(sys, "_MEIPASS", ""), "MirrorDroidMobile.apk"),
        ]
        found_path = ""
        for p in apk_candidates:
            if p and os.path.exists(p):
                found_path = os.path.abspath(p)
                break

        if found_path:
            clipboard = QApplication.clipboard()
            if clipboard:
                clipboard.setText(found_path)
            QMessageBox.information(
                self,
                "MirrorDroid Mobile APK Siap",
                f"File APK tersedia di:\n{found_path}\n\n(Lokasi file telah disalin ke clipboard).\n"
                f"Jalankan 'install_apk_to_phone.bat' untuk menginstal langsung ke HP."
            )
        else:
            QMessageBox.information(
                self,
                "MirrorDroid Mobile APK",
                "Jalankan 'python android_client/build_apk.py' untuk membangun APK terbaru."
            )

    def _get_api_base(self) -> str:
        url = self.input_signaling_url.text().strip()
        if not url:
            url = "http://127.0.0.1:8080"
        return url.rstrip('/')

    def _update_auth_ui(self):
        sess = self.auth_manager.get_session()
        if sess:
            is_google = not sess.get("is_dev") and not sess.get("is_hostkey")
            dev_badge = (
                " (Mode Dev)"
                if sess.get("is_dev")
                else (" (Link Permanen)" if sess.get("is_hostkey") else "")
            )
            name = sess.get("name") or "Abzaa"
            if hasattr(self, "lbl_profile_name"):
                self.lbl_profile_name.setText(name)
            if hasattr(self, "lbl_avatar"):
                initial = (name[0] if name else "A").upper()
                self.lbl_avatar.setText(initial)
            if hasattr(self, "btn_vip_badge"):
                self.btn_vip_badge.setText("Akun Google Aktif" if is_google else "Get VIP/SVIP")

            self.lbl_google_status.setText(f"● Akun: Terhubung{dev_badge}")
            self.lbl_google_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #15803D;")
            self.lbl_user_info.setText(f"Login sebagai: {name} ({sess.get('email', '')})")
            if is_google:
                self.btn_login_google.setText("✓ Terhubung Akun Google")
                self.btn_login_google.setEnabled(False)
                self.btn_dev_auth.setEnabled(False)
            else:
                self.btn_login_google.setText("🔑 Login dengan Google (Browser)")
                self.btn_login_google.setEnabled(True)
                self.btn_dev_auth.setEnabled(False)
            self.btn_logout.setEnabled(True)
            self.btn_google_bridge.setEnabled(True)
        else:
            if hasattr(self, "lbl_profile_name"):
                self.lbl_profile_name.setText("Abzaa")
            if hasattr(self, "lbl_avatar"):
                self.lbl_avatar.setText("A")
            if hasattr(self, "btn_vip_badge"):
                self.btn_vip_badge.setText("Get VIP/SVIP")

            self.lbl_google_status.setText("● Status Akun: Belum Login")
            self.lbl_google_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #e3b341;")
            self.lbl_user_info.setText("Silakan login dengan Google untuk mengaktifkan akses jarak jauh.")
            self.btn_login_google.setText("🔑 Login dengan Google (Browser)")
            self.btn_login_google.setEnabled(True)
            self.btn_dev_auth.setEnabled(True)
            self.btn_logout.setEnabled(False)
            self.btn_google_bridge.setEnabled(False)
            self.lbl_bridge_code.setText("")

    def _login_google(self):
        self.btn_login_google.setEnabled(False)
        self.btn_login_google.setText("⏳ Menunggu Google di Browser...")
        self.lbl_user_info.setText("Membuka browser untuk Google Sign-In... (selesaikan login di browser)")
        self.auth_manager.start_oauth_flow(
            on_success=self._on_auth_success,
            on_error=self._on_auth_error,
            signaling_base_url=self._get_api_base(),
        )

    def _create_google_bridge_code(self):
        sess = self.auth_manager.get_session()
        if not sess or not sess.get("token"):
            return
        self._ensure_signaling_server_running()
        api_base = self._get_api_base()
        # Use permanent secret HostKey when running in Dev Mode so 6-digit PIN works seamlessly over 4G
        is_google = not sess.get("is_dev") and not sess.get("is_hostkey")
        bridge_token = sess.get("token") if is_google else (getattr(self, "_remote_pair_key", "") or sess.get("token"))
        try:
            req = urllib.request.Request(
                f"{api_base}/v1/auth/google-bridge",
                data=json.dumps({"token": bridge_token}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {bridge_token}"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                pin = data.get("code", "")
                self.lbl_bridge_code.setText(f"🔑 Kode Cepat 6-Digit HP: {pin}  (berlaku 2 menit)")
                if pin:
                    if self._global_url:
                        self._publish_pin_rendezvous(pin, self._global_url)
                    else:
                        if not self.chk_global_tunnel.isChecked():
                            self.chk_global_tunnel.setChecked(True)
                        def _pub_when_ready(url, prov):
                            self._publish_pin_rendezvous(pin, url)
                        self.tunnel_manager.start(local_port=8080, on_url=_pub_when_ready)
        except Exception as e:
            QMessageBox.warning(self, "Gagal Membuat Kode", f"Tidak bisa membuat kode login Google:\n{e}")

    def _login_dev(self):
        self.auth_manager.set_dev_session()
        self._update_auth_ui()
        QMessageBox.information(
            self,
            "Mode Pengembang Aktif",
            "Autentikasi lokal aktif untuk pengujian (tidak menghubungi server Google)."
        )

    def _logout(self):
        self._toggle_presence(False)
        self.chk_online_presence.setChecked(False)
        self.auth_manager.sign_out()
        self._update_auth_ui()

    def _on_auth_success(self, sess: Dict[str, Any]):
        def _done():
            self._update_auth_ui()
            if not self.chk_online_presence.isChecked():
                self.chk_online_presence.setChecked(True)
            if self.settings_manager.current.remote_auto_global and not self.chk_global_tunnel.isChecked():
                self.chk_global_tunnel.setChecked(True)
            self._send_presence_heartbeat()
            self._refresh_connection_guide()
        QTimer.singleShot(0, self, _done)

    def _on_auth_error(self, err_msg: str):
        def show_err():
            self._update_auth_ui()
            QMessageBox.warning(self, "Autentikasi Gagal", err_msg)
        QTimer.singleShot(0, self, show_err)

    def _load_permanent_settings_ui(self):
        """Restores saved permanent link setup into UI widgets."""
        s = self.settings_manager.current
        idx = self.combo_access_mode.findData(s.remote_access_mode)
        if idx >= 0:
            self.combo_access_mode.setCurrentIndex(idx)
        if s.remote_static_url:
            self.input_static_url.setText(s.remote_static_url)
            if s.remote_access_mode == "permanent_url":
                self.input_signaling_url.setText(s.remote_static_url)
        if s.remote_tunnel_token:
            self.input_tunnel_token.setText(s.remote_tunnel_token)
        if hasattr(self, "input_firebase_url") and getattr(s, "remote_firebase_url", ""):
            self.input_firebase_url.setText(s.remote_firebase_url)
        for chk, val in [
            (self.chk_auto_online, s.remote_auto_online),
            (self.chk_windows_startup, s.remote_autostart_windows),
            (self.chk_auto_approve_google, s.auto_approve_same_google),
        ]:
            chk.blockSignals(True)
            chk.setChecked(bool(val))
            chk.blockSignals(False)
        self._on_access_mode_changed()

    def _on_auto_online_toggled(self, checked: bool):
        self.settings_manager.current.remote_auto_online = bool(checked)
        self.settings_manager.save()

    def _on_windows_startup_toggled(self, checked: bool):
        self.settings_manager.current.remote_autostart_windows = bool(checked)
        self.settings_manager.save()
        set_windows_autostart(bool(checked))

    def _on_auto_approve_google_toggled(self, checked: bool):
        self.settings_manager.current.auto_approve_same_google = bool(checked)
        self.settings_manager.save()

    def _emit_presence_changed(self):
        if not PYSIDE_AVAILABLE:
            return
        is_on = self.chk_online_presence.isChecked()
        label = "🌐 Global" if (is_on and self._global_url) else ("🟢 Online" if is_on else "⚪ Offline")
        self.presence_status_changed.emit(is_on, label)

    def _apply_startup_automation(self):
        """Activates background auto-start, local signaling, and Online Presence automatically."""
        if self._startup_done:
            return
        self._startup_done = True
        s = self.settings_manager.current
        if s.remote_autostart_windows:
            set_windows_autostart(True)
        if s.remote_auto_online:
            if not self.chk_online_presence.isChecked():
                self.chk_online_presence.setChecked(True)
            if s.remote_auto_global and not self.chk_global_tunnel.isChecked():
                self.chk_global_tunnel.setChecked(True)

    def _on_access_mode_changed(self):
        mode = self.combo_access_mode.currentData()
        self.input_static_url.setEnabled(mode in ("permanent_url", "cloudflare_token"))
        self.input_tunnel_token.setEnabled(mode == "cloudflare_token")

    def _save_permanent_setup(self):
        """Persists user's 1 permanent link configuration for this computer."""
        mode = self.combo_access_mode.currentData() or "lan"
        static_url = self.input_static_url.text().strip().rstrip("/")
        tunnel_tok = self.input_tunnel_token.text().strip()
        dev_id = self.input_device_id.text().strip() or self._remote_device_id

        if mode in ("permanent_url", "cloudflare_token") and not static_url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "URL Tidak Valid", "Masukkan URL lengkap berawalan https:// atau http://")
            return
        if mode == "cloudflare_token" and not tunnel_tok:
            QMessageBox.warning(self, "Token Wajib Diisi", "Masukkan Token Cloudflare Tunnel untuk mode Tunnel Permanen.")
            return

        s = self.settings_manager.current
        s.remote_device_id = dev_id
        s.remote_access_mode = mode
        s.remote_static_url = static_url
        s.remote_tunnel_token = tunnel_tok
        if hasattr(self, "input_firebase_url"):
            s.remote_firebase_url = self.input_firebase_url.text().strip().rstrip("/")
        self.settings_manager.save()
        self._remote_device_id = dev_id

        if mode == "permanent_url":
            self.input_signaling_url.setText(static_url)
            self._global_url = static_url
        else:
            self.input_signaling_url.setText("http://127.0.0.1:8080")
            if mode == "cloudflare_token":
                self._global_url = static_url

        # Activate hostkey session automatically when permanent mode is chosen (unless Google logged in)
        sess = self.auth_manager.get_session()
        if mode in ("permanent_url", "cloudflare_token") and (not sess or sess.get("is_dev") or sess.get("is_hostkey")):
            self.auth_manager.set_hostkey_session(self._remote_pair_key, dev_id)
            self._update_auth_ui()

        self._refresh_connection_guide()
        QMessageBox.information(
            self,
            "Setup Permanen Tersimpan",
            f"1 Link Permanen untuk komputer ini sudah siap:\n\n{self._get_share_url(auto_quick=True)}"
        )

    def _refresh_trusted_devices_ui(self):
        """Populates the trusted mobile devices list widget."""
        if not hasattr(self, "list_trusted_devices"):
            return
        self.list_trusted_devices.clear()
        trusted = self.settings_manager.get_trusted_remote_devices()
        if not trusted:
            item = QListWidgetItem("Belum ada perangkat terpercaya. Perangkat yang diizinkan pertama kali akan muncul di sini.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_trusted_devices.addItem(item)
            return
        for mob_id, info in trusted.items():
            perm = "Kontrol Penuh" if info.get("permission") == "control" else "Lihat Saja"
            item = QListWidgetItem(f"● {info.get('name', mob_id)}  ·  [{perm}]  (ID: {mob_id})")
            item.setData(Qt.ItemDataRole.UserRole, mob_id)
            self.list_trusted_devices.addItem(item)

    def _revoke_selected_trusted_device(self):
        selected = self.list_trusted_devices.selectedItems()
        if not selected:
            return
        mob_id = selected[0].data(Qt.ItemDataRole.UserRole)
        if mob_id:
            self.settings_manager.revoke_trusted_remote_device(mob_id)
            self._refresh_trusted_devices_ui()

    def _get_share_url(self, auto_quick: bool = True) -> str:
        """Returns permanent configured link if set, else active Global/Wi-Fi URL."""
        dev_id = (self.input_device_id.text().strip() if hasattr(self, "input_device_id") else "") or self._remote_device_id
        s = self.settings_manager.current
        mode = s.remote_access_mode
        sess = self.auth_manager.get_session()
        use_hostkey = (not sess or sess.get("is_hostkey") or sess.get("is_dev")) and bool(self._remote_pair_key)
        key_frag = f"#k={urllib.parse.quote(self._remote_pair_key)}" if use_hostkey else ""

        if mode in ("permanent_url", "cloudflare_token") and s.remote_static_url:
            base = s.remote_static_url.rstrip("/")
            if not auto_quick:
                return base
            return f"{base}/c/{urllib.parse.quote(dev_id)}{key_frag}"

        base = self._global_url if self._global_url else f"http://{self.local_ip}:8080"
        if not auto_quick:
            return base
        return f"{base}/c/{urllib.parse.quote(dev_id)}{key_frag}"

    def _refresh_network_state(self):
        """Polls active LAN IPv4 off the UI thread so switching Wi-Fi updates links & QR without stutter."""
        if getattr(self, "_net_refresh_in_flight", False):
            return
        self._net_refresh_in_flight = True

        def _probe_ip():
            try:
                new_ip = get_local_ip()
            except Exception:
                new_ip = self.local_ip
            try:
                QTimer.singleShot(0, self, lambda ip=new_ip: self._apply_network_state(ip))
            except RuntimeError:
                self._net_refresh_in_flight = False

        threading.Thread(target=_probe_ip, daemon=True).start()

    def _apply_network_state(self, new_ip: str):
        self._net_refresh_in_flight = False
        if new_ip and new_ip != self.local_ip:
            logger.info(f"Network interface changed: {self.local_ip} -> {new_ip}")
            self.local_ip = new_ip
            self._refresh_connection_guide()
            if self.chk_online_presence.isChecked():
                self._send_presence_heartbeat()

    def _refresh_connection_guide(self):
        """Updates status guide text and crisp scannable QR code in Tab 1."""
        share_url = self._get_share_url(auto_quick=True)
        s = self.settings_manager.current
        is_perm = s.remote_access_mode in ("permanent_url", "cloudflare_token") and bool(s.remote_static_url)
        display_base = (s.remote_static_url if is_perm else self._global_url) or f"http://{self.local_ip}:8080"

        if self.chk_online_presence.isChecked():
            if is_perm:
                self.lbl_presence_status.setText("◈ ONLINE PERMANEN (1 Link Tetap)")
                self.lbl_presence_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #38BDF8;")
                self.lbl_presence_guide.setText(
                    f"✔ Link Permanen Aktif (tidak berubah walau ganti Wi-Fi):\n"
                    f"▸ {share_url}"
                )
                self.lbl_qr_caption.setText("Scan QR (Link Permanen)")
            elif self._global_url:
                self.lbl_presence_status.setText("◈ ONLINE GLOBAL (Bisa Dari Mana Saja)")
                self.lbl_presence_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #38BDF8;")
                self.lbl_presence_guide.setText(
                    f"✔ Terbuka secara Global (HTTPS):\n"
                    f"▸ {share_url}\n"
                    f"(Untuk 1 link permanen yang tidak pernah berubah, atur di Tab 'Link Permanen')."
                )
                self.lbl_qr_caption.setText("Scan QR (Global Internet)")
            else:
                self.lbl_presence_status.setText(f"● ONLINE WI-FI ({self.local_ip})")
                self.lbl_presence_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #00F29B;")
                self.lbl_presence_guide.setText(
                    f"✔ Siap di Wi-Fi! Scan QR atau buka di Aplikasi Android / Browser:\n"
                    f"▸ {share_url}"
                )
                self.lbl_qr_caption.setText(f"Scan QR ({self.local_ip})")
        else:
            self.lbl_presence_status.setText("○ Kehadiran: Offline (Belum Terlihat di HP)")
            self.lbl_presence_status.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #94A3B8;")
            self.lbl_presence_guide.setText(
                f"IP Wi-Fi saat ini: {self.local_ip}\n"
                f"Klik tombol hijau di bawah untuk online (konfirmasi HP hanya diminta sekali saat pertama kali)."
            )
            self.lbl_qr_caption.setText("Scan dari Kamera HP")

        if share_url != self._last_qr_url:
            self._last_qr_url = share_url
            pix = generate_qr_pixmap(share_url, 152)
            if pix is not None:
                self.lbl_qr_image.setPixmap(pix)
            else:
                self.lbl_qr_image.setText(f"{display_base}")

    def _sync_global_url_to_server(self, url_str: str):
        """Informs local signaling server about active global tunnel URL."""
        api_base = self._get_api_base()
        if "127.0.0.1" not in api_base and "localhost" not in api_base:
            return
        def _post():
            try:
                req = urllib.request.Request(
                    f"{api_base}/v1/network-info/global-url",
                    data=json.dumps({"globalUrl": url_str}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(req, timeout=3)
            except Exception as e:
                logger.debug(f"Global URL sync notice: {e}")
        import threading
        threading.Thread(target=_post, daemon=True).start()

    def _toggle_global_tunnel(self, enabled: bool):
        if getattr(self, "_startup_done", False):
            self.settings_manager.current.remote_auto_global = bool(enabled)
            self.settings_manager.save()
        if enabled:
            if not self.chk_online_presence.isChecked():
                self.chk_online_presence.setChecked(True)
            else:
                self._ensure_signaling_server_running()

            s = self.settings_manager.current
            if s.remote_access_mode == "permanent_url" and s.remote_static_url:
                self._global_url = s.remote_static_url
                self._refresh_connection_guide()
                self._emit_presence_changed()
                return

            self.lbl_presence_status.setText("⏳ Memulai Tunnel Global...")
            self.lbl_presence_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #e3b341;")
            self.lbl_presence_guide.setText("Sedang membuka jalur HTTPS global...")

            def _on_url(url: str, provider: str):
                def _apply():
                    self._global_url = url
                    self._sync_global_url_to_server(url)
                    self._publish_rendezvous(url, force=True)
                    self._refresh_connection_guide()
                    self._emit_presence_changed()
                QTimer.singleShot(0, self, _apply)

            def _on_status(msg: str):
                QTimer.singleShot(0, self, lambda m=msg: self.lbl_presence_guide.setText(m))

            def _on_err(err: str):
                def _fail():
                    self._global_url = None
                    self.chk_global_tunnel.setChecked(False)
                    self._refresh_connection_guide()
                    self._emit_presence_changed()
                    if self.isVisible() and not self.background_mode:
                        QMessageBox.warning(self, "Tunnel Global Gagal", err)
                QTimer.singleShot(0, self, _fail)

            if s.remote_access_mode == "cloudflare_token" and s.remote_tunnel_token and s.remote_static_url:
                self.tunnel_manager.start_named_cloudflare(
                    tunnel_token=s.remote_tunnel_token,
                    fixed_url=s.remote_static_url,
                    on_url=_on_url,
                    on_status=_on_status,
                    on_error=_on_err,
                )
            else:
                self.tunnel_manager.start(local_port=8080, on_url=_on_url, on_status=_on_status, on_error=_on_err)
        else:
            self._publish_rendezvous_offline()
            self.tunnel_manager.stop()
            self._global_url = None
            self._sync_global_url_to_server("")
            self._refresh_connection_guide()
            self._emit_presence_changed()

    def _publish_rendezvous_offline(self):
        """Publishes offline status to rendezvous channels when tunnel stops or signs out."""
        def _do_off():
            import hashlib
            sess = self.auth_manager.get_session()
            if not sess:
                sess = self.auth_manager.restore_saved_session(self._get_api_base())
            user = (sess.get("user") or {}) if sess else {}
            email = (user.get("email") or (sess.get("email") if sess else "") or "").strip().lower()
            sub = (user.get("sub") or (sess.get("sub") if sess else "") or "").strip()

            target_hashes = []
            pair_key = (getattr(self, "_remote_pair_key", "") or "").strip()
            if pair_key:
                target_hashes.append("md_hostkey_" + hashlib.sha256(f"mirrordroid_hostkey_{pair_key}".encode('utf-8')).hexdigest()[:32])
            if email:
                target_hashes.append("md_account_" + hashlib.sha256(f"mirrordroid_google_{email}".encode('utf-8')).hexdigest()[:32])
            if sub:
                target_hashes.append("md_account_" + hashlib.sha256(f"mirrordroid_sub_{sub}".encode('utf-8')).hexdigest()[:32])

            payload = json.dumps({
                "globalUrl": "",
                "computerName": socket.gethostname(),
                "deviceId": self._remote_device_id,
                "email": email,
                "updated": int(time.time()),
                "status": "offline"
            }).encode('utf-8')

            fb_base = (getattr(self.settings_manager.current, "remote_firebase_url", "") or os.environ.get("FIREBASE_DATABASE_URL", "")).strip().rstrip("/")
            if fb_base:
                for chan in target_hashes:
                    try:
                        fb_req = urllib.request.Request(
                            f"{fb_base}/rendezvous/{chan}.json",
                            data=payload,
                            headers={"Content-Type": "application/json"},
                            method="PUT"
                        )
                        urllib.request.urlopen(fb_req, timeout=4)
                    except Exception:
                        pass

            for chan in target_hashes:
                for base_ntfy in RENDEZVOUS_NTFY_SERVERS:
                    try:
                        req = urllib.request.Request(
                            f"{base_ntfy}/{chan}",
                            data=payload,
                            headers={"Title": "MirrorDroid Rendezvous Offline", "Tags": "computer"}
                        )
                        urllib.request.urlopen(req, timeout=4)
                    except Exception:
                        pass

        import threading
        threading.Thread(target=_do_off, daemon=True).start()

    def _publish_rendezvous(self, url: str, force: bool = False):
        """
        Publishes active global URL to cloud rendezvous channel for verified Google users.
        Enables 4G/cellular mobile phones outside local Wi-Fi to locate the laptop automatically without manual pasting.
        Includes rate-limit throttling to prevent HTTP 429 and auto-syncs via ADB to connected phones.
        """
        if not url:
            return

        now = time.time()
        last_url = getattr(self, "_last_published_url", None)
        last_time = getattr(self, "_last_published_time", 0.0)
        if not force and last_url == url and (now - last_time < 120.0):
            # Throttle redundant heartbeats
            return
        if not force and last_url == url and (now - last_time < 600.0):
            # Avoid rate-limiting public ntfy relays when URL has not changed
            return
        self._last_published_url = url
        self._last_published_time = now

        # Auto-sync active global URL & HostKey via ADB to connected phones (USB or Wi-Fi)
        threading.Thread(target=self._push_adb_sync, args=(url, False), daemon=True).start()

        def _do_publish():
            import hashlib
            sess = self.auth_manager.get_session()
            if not sess:
                sess = self.auth_manager.restore_saved_session(self._get_api_base())
            user = (sess.get("user") or {}) if sess else {}
            email = (user.get("email") or (sess.get("email") if sess else "") or "").strip().lower()
            sub = (user.get("sub") or (sess.get("sub") if sess else "") or "").strip()

            target_hashes = []
            pair_key = (getattr(self, "_remote_pair_key", "") or "").strip()
            if pair_key:
                target_hashes.append("md_hostkey_" + hashlib.sha256(f"mirrordroid_hostkey_{pair_key}".encode('utf-8')).hexdigest()[:32])
            if email:
                target_hashes.append("md_account_" + hashlib.sha256(f"mirrordroid_google_{email}".encode('utf-8')).hexdigest()[:32])
            if sub:
                target_hashes.append("md_account_" + hashlib.sha256(f"mirrordroid_sub_{sub}".encode('utf-8')).hexdigest()[:32])

            payload = json.dumps({
                "globalUrl": url,
                "computerName": socket.gethostname(),
                "deviceId": self._remote_device_id,
                "email": email,
                "updated": int(time.time()),
                "status": "online"
            }).encode('utf-8')

            fb_base = (getattr(self.settings_manager.current, "remote_firebase_url", "") or os.environ.get("FIREBASE_DATABASE_URL", "")).strip().rstrip("/")
            if fb_base:
                for chan in target_hashes:
                    try:
                        fb_req = urllib.request.Request(
                            f"{fb_base}/rendezvous/{chan}.json",
                            data=payload,
                            headers={"Content-Type": "application/json"},
                            method="PUT"
                        )
                        urllib.request.urlopen(fb_req, timeout=4)
                        logger.info(f"Published global rendezvous to Google Firebase Realtime Database: {chan}")
                    except Exception as e:
                        logger.debug(f"Firebase rendezvous note ({chan}): {e}")

            from concurrent.futures import ThreadPoolExecutor

            def _post_one(chan_name: str, base_ntfy: str):
                try:
                    req = urllib.request.Request(
                        f"{base_ntfy}/{chan_name}",
                        data=payload,
                        headers={"Title": "MirrorDroid Rendezvous", "Tags": "computer"}
                    )
                    urllib.request.urlopen(req, timeout=4)
                    logger.info(f"Published global rendezvous to {base_ntfy}/{chan_name}")
                except Exception as e:
                    logger.debug(f"Rendezvous publish note ({base_ntfy}/{chan_name}): {e}")

            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(_post_one, c, b) for c in target_hashes for b in RENDEZVOUS_NTFY_SERVERS]
                for fut in futures:
                    try:
                        fut.result(timeout=5)
                    except Exception:
                        pass

        threading.Thread(target=_do_publish, daemon=True).start()

    def _push_adb_sync(self, target_url: str, only_unsynced: bool = False):
        if not target_url:
            return
        try:
            from client.adb import AdbManager
            adb_mgr = AdbManager()
            devices = adb_mgr.list_devices(auto_recover=False)
            pair_key = (getattr(self, "_remote_pair_key", "") or "").strip()
            dev_id = (getattr(self, "_remote_device_id", "") or f"LAPTOP-{socket.gethostname().upper()}").strip()
            comp_name = socket.gethostname()
            synced_map = getattr(self, "_synced_adb_targets", None)
            if synced_map is None:
                synced_map = {}
                self._synced_adb_targets = synced_map
            sig = f"{target_url}|{pair_key}|{dev_id}"
            for d in devices:
                if getattr(d, 'state', None) and getattr(d.state, 'value', str(d.state)) == 'device':
                    if only_unsynced and synced_map.get(d.serial) == sig:
                        continue
                    synced_map[d.serial] = sig
                    extras = (
                        f"--es global_url '{target_url}' "
                        f"--es host_key '{pair_key}' "
                        f"--es device_id '{dev_id}' "
                        f"--es computer_name '{comp_name}'"
                    )
                    # Send both explicit component (wakes closed APK via SyncReceiver) and legacy action
                    adb_mgr._run_adb([
                        "-s", d.serial, "shell",
                        f"am broadcast -a com.mirrordroid.SET_GLOBAL_URL -n com.mirrordroid.mobile/.SyncReceiver {extras} 2>/dev/null || true; "
                        f"am broadcast -a com.mirrordroid.SET_GLOBAL_URL -p com.mirrordroid.mobile {extras} 2>/dev/null || true"
                    ], timeout=3)
        except Exception:
            pass

    def _publish_pin_rendezvous(self, pin: str, url: str):
        """Publishes 6-digit PIN rendezvous mapping to cloud so phone on 4G can pair instantly."""
        if not pin or not url:
            return

        def _do_pin():
            import hashlib
            pin_chan = "md_pin_" + hashlib.sha256(f"mirrordroid_pin_{pin.strip()}".encode('utf-8')).hexdigest()[:32]
            payload = json.dumps({
                "globalUrl": url,
                "pin": pin.strip(),
                "computerName": socket.gethostname(),
                "deviceId": self._remote_device_id,
                "updated": int(time.time())
            }).encode('utf-8')
            fb_base = (getattr(self.settings_manager.current, "remote_firebase_url", "") or os.environ.get("FIREBASE_DATABASE_URL", "")).strip().rstrip("/")
            if fb_base:
                try:
                    fb_req = urllib.request.Request(
                        f"{fb_base}/pins/{pin_chan}.json",
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="PUT"
                    )
                    urllib.request.urlopen(fb_req, timeout=4)
                    logger.info(f"Published PIN rendezvous to Google Firebase Realtime Database: {pin_chan}")
                except Exception as e:
                    logger.debug(f"Firebase PIN rendezvous note: {e}")

            for base_ntfy in RENDEZVOUS_NTFY_SERVERS:
                try:
                    req = urllib.request.Request(
                        f"{base_ntfy}/{pin_chan}",
                        data=payload,
                        headers={"Title": "MirrorDroid PIN Rendezvous", "Tags": "pin"}
                    )
                    urllib.request.urlopen(req, timeout=4)
                    logger.info(f"Published PIN rendezvous to {base_ntfy}/{pin_chan}")
                except Exception as e:
                    logger.debug(f"PIN rendezvous note ({base_ntfy}): {e}")

        import threading
        threading.Thread(target=_do_pin, daemon=True).start()

    def _toggle_presence(self, enabled: bool):
        if enabled:
            s = self.settings_manager.current
            if not self.auth_manager.is_authenticated():
                if s.remote_access_mode in ("permanent_url", "cloudflare_token") and s.remote_static_url:
                    self.auth_manager.set_hostkey_session(self._remote_pair_key, self.input_device_id.text().strip())
                else:
                    logger.info("Auto-activating dev session for local network presence...")
                    self.auth_manager.set_dev_session()
                self._update_auth_ui()

            # Auto-enable global tunnel whenever presence is activated so cellular 4G/5G works out-of-the-box
            if (s.remote_auto_global or (s.remote_access_mode == "cloudflare_token" and s.remote_tunnel_token)) and not self.chk_global_tunnel.isChecked():
                self.chk_global_tunnel.setChecked(True)

            threading.Thread(target=self._ensure_signaling_server_running, daemon=True).start()
            self._refresh_network_state()
            self._send_presence_heartbeat()
            self._heartbeat_timer.start(15000)  # Heartbeat every 15s
            self._pair_poll_timer.start(1000)   # Check pair requests every 1s for instant auto-connect
            logger.info("Presence enabled: Broadcasting device presence and polling pair requests.")

            self.btn_toggle_presence.setText("⏹ Nonaktifkan Kehadiran Online")
            self.btn_toggle_presence.setObjectName("danger")
            self.btn_toggle_presence.setStyleSheet("font-size: 13px; padding: 10px; font-weight: bold;")
            self._refresh_connection_guide()
            self._emit_presence_changed()
        else:
            self._heartbeat_timer.stop()
            self._pair_poll_timer.stop()
            self.chk_global_tunnel.blockSignals(True)
            self.chk_global_tunnel.setChecked(False)
            self.chk_global_tunnel.blockSignals(False)
            self.tunnel_manager.stop()
            self._global_url = None
            self._sync_global_url_to_server("")
            logger.info("Presence disabled.")
            self.btn_toggle_presence.setText("⚡ Aktifkan Kehadiran Online (1-Klik)")
            self.btn_toggle_presence.setObjectName("primary")
            self.btn_toggle_presence.setStyleSheet("font-size: 13px; padding: 10px; font-weight: bold;")
            self._refresh_connection_guide()
            self._emit_presence_changed()

    def _send_presence_heartbeat(self):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        if self._global_url:
            self._sync_global_url_to_server(self._global_url)
            self._publish_rendezvous(self._global_url)
            now_adb = time.time()
            if (
                getattr(self, "_last_adb_sync_url", None) != self._global_url
                or (now_adb - getattr(self, "_last_adb_sync_time", 0.0)) >= 120.0
            ):
                self._last_adb_sync_url = self._global_url
                self._last_adb_sync_time = now_adb
                threading.Thread(target=self._push_adb_sync, args=(self._global_url, True), daemon=True).start()

        api_base = self._get_api_base()
        dev_id = self.input_device_id.text().strip() or f"LAPTOP-{socket.gethostname().upper()}"
        pair_key = (getattr(self, "_remote_pair_key", "") or "").strip()

        def _do_req():
            try:
                tok = self.auth_manager.ensure_fresh_token(api_base) or sess.get("token")
                payload = {
                    "deviceId": dev_id,
                    "deviceName": f"{socket.gethostname()} (MirrorDroid Desktop)",
                    "capabilities": ["screen_share", "remote_control"],
                    "token": tok,
                }
                if pair_key:
                    payload["hostKeyToken"] = pair_key
                url = f"{api_base}/v1/devices"
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"}
                )
                with urllib.request.urlopen(req, timeout=4) as resp:
                    pass
            except Exception as e:
                logger.debug(f"Presence heartbeat error: {e}")

        threading.Thread(target=_do_req, daemon=True).start()

    def _check_pending_pair_requests(self):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        api_base = self._get_api_base()
        dev_id = self.input_device_id.text().strip()

        def _poll():
            try:
                tok = self.auth_manager.ensure_fresh_token(api_base) or sess.get("token")
                url = f"{api_base}/v1/pair-requests/pending?deviceId={urllib.parse.quote(dev_id)}"
                req = urllib.request.Request(
                    url,
                    headers={"Authorization": f"Bearer {tok}"}
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    requests = data.get("requests", [])
                    for r in requests:
                        rid = r.get("requestId")
                        if rid and rid not in self._processing_request_ids:
                            self._processing_request_ids.add(rid)
                            QTimer.singleShot(0, self, lambda req_item=r: self._handle_incoming_pair_request(req_item))
                            break
            except Exception as e:
                logger.debug(f"Pair polling error: {e}")

        threading.Thread(target=_poll, daemon=True).start()

    def _handle_incoming_pair_request(self, req_data: Dict[str, Any]):
        """Auto-approves trusted devices or same-Google-account requests with zero confirmation prompt."""
        request_id = req_data.get("requestId")
        mobile_name = req_data.get("mobileName", "Smartphone Android")
        mobile_dev_id = req_data.get("mobileDeviceId") or mobile_name
        auth_method = req_data.get("authMethod", "")

        trusted = self.settings_manager.get_trusted_remote_devices()
        if mobile_dev_id in trusted:
            saved_perm = trusted[mobile_dev_id].get("permission", "control")
            logger.info(f"Auto-approving trusted device: {mobile_name} ({mobile_dev_id}) [{saved_perm}]")
            self.lbl_details.setText(f"🟢 Terhubung otomatis ke perangkat terpercaya: {mobile_name}")
            self._submit_pair_decision(request_id, "approve", saved_perm)
            return

        if auth_method == "google" and getattr(self.settings_manager.current, "auto_approve_same_google", True):
            logger.info(f"Auto-approving same Google account device without 2x prompt: {mobile_name} ({mobile_dev_id})")
            self.settings_manager.trust_remote_device(mobile_dev_id, mobile_name, "control")
            self._refresh_trusted_devices_ui()
            self.lbl_details.setText(f"🟢 Terhubung otomatis via Akun Google: {mobile_name}")
            self._submit_pair_decision(request_id, "approve", "control")
            return

        if auth_method == "hostkey":
            logger.info(f"Auto-approving permanent hostkey link device: {mobile_name} ({mobile_dev_id})")
            self.settings_manager.trust_remote_device(mobile_dev_id, mobile_name, "control")
            self._refresh_trusted_devices_ui()
            self.lbl_details.setText(f"🟢 Terhubung otomatis via Link Permanen: {mobile_name}")
            self._submit_pair_decision(request_id, "approve", "control")
            return

        self._prompt_pairing_request(req_data)

    def _prompt_pairing_request(self, req_data: Dict[str, Any]):
        # Temporarily pause polling while first-time confirmation dialog is open
        self._pair_poll_timer.stop()

        request_id = req_data.get("requestId")
        mobile_name = req_data.get("mobileName", "Smartphone Android")
        mobile_dev_id = req_data.get("mobileDeviceId") or mobile_name

        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Konfirmasi Perangkat Baru (Hanya Sekali)")
        msg_box.setText(
            f"📱 <b>{mobile_name}</b> pertama kali meminta koneksi ke laptop ini.<br><br>"
            "Pilih tingkat izin akses yang ingin Anda berikan:"
        )
        chk_remember = QCheckBox("Ingat perangkat ini (otomatis terhubung berikutnya tanpa konfirmasi lagi)")
        chk_remember.setChecked(True)
        msg_box.setCheckBox(chk_remember)

        btn_view = msg_box.addButton("Lihat Saja (Tanpa Kontrol)", QMessageBox.ButtonRole.ActionRole)
        btn_control = msg_box.addButton("Izinkan Kontrol Penuh", QMessageBox.ButtonRole.AcceptRole)
        msg_box.addButton("Tolak", QMessageBox.ButtonRole.RejectRole)

        msg_box.exec()
        clicked = msg_box.clickedButton()

        action = "reject"
        permission = "view"

        if clicked == btn_control:
            action = "approve"
            permission = "control"
        elif clicked == btn_view:
            action = "approve"
            permission = "view"
        else:
            action = "reject"

        if action == "approve" and chk_remember.isChecked():
            self.settings_manager.trust_remote_device(mobile_dev_id, mobile_name, permission)
            self._refresh_trusted_devices_ui()

        # Submit decision to signaling backend
        self._submit_pair_decision(request_id, action, permission)

        # Resume polling
        if self.chk_online_presence.isChecked():
            self._pair_poll_timer.start(2500)

    def _submit_pair_decision(self, request_id: str, action: str, permission: str):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        api_base = self._get_api_base()
        token = sess.get("token")
        payload = {
            "action": action,
            "permission": permission,
            "token": token
        }

        def _post_worker():
            try:
                url = f"{api_base}/v1/pair-requests/{request_id}/decision"
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    resp_data = json.loads(resp.read().decode('utf-8'))
                    if resp_data.get("status") == "approved":
                        session_id = resp_data.get("sessionId")
                        QTimer.singleShot(
                            0,
                            self,
                            lambda sid=session_id, perm=permission: self._start_desktop_sender_for_session(sid, perm)
                        )
            except Exception as e:
                logger.error(f"Failed to submit pair decision: {e}")

        threading.Thread(target=_post_worker, daemon=True).start()

    def _ensure_signaling_server_running(self) -> bool:
        """Starts the local Node.js signaling server if configured for local host."""
        api_base = self._get_api_base()
        if "127.0.0.1" not in api_base and "localhost" not in api_base:
            return True

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.15)
        res = sock.connect_ex(("127.0.0.1", 8080))
        sock.close()

        if res == 0:
            return True

        signaling_dir, _ = get_component_paths()
        node_bin = get_node_path()

        if not os.path.isdir(signaling_dir):
            return False

        if not os.path.isdir(os.path.join(signaling_dir, "node_modules")):
            npm_bin = shutil.which("npm")
            if npm_bin:
                try:
                    subprocess.run(
                        [npm_bin, "install", "--omit=dev"],
                        cwd=signaling_dir,
                        timeout=120,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                    )
                except Exception as npm_err:
                    logger.debug(f"Auto npm install notice: {npm_err}")

        try:
            self._signaling_proc = subprocess.Popen(
                [node_bin, "server.js"],
                cwd=signaling_dir,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
            # Wait up to 3 seconds for port 8080
            for _ in range(15):
                time.sleep(0.2)
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if s.connect_ex(("127.0.0.1", 8080)) == 0:
                    s.close()
                    return True
                s.close()
        except Exception as e:
            logger.error(f"Error starting signaling server: {e}")
            return False

        return False

    def _start_desktop_sender_for_session(self, session_id: str, permission: str):
        """Launches desktop sender process bound to an authenticated session."""
        if self._sender_proc and self._sender_proc.poll() is None:
            try:
                self._sender_proc.terminate()
                self._sender_proc.wait(timeout=1.5)
            except Exception:
                pass
            self._sender_proc = None

        _, sender_dir = get_component_paths()
        python_bin = get_python_path()
        sender_script = os.path.join(sender_dir, "sender.py")

        sess = self.auth_manager.get_session()
        token = sess.get("token") if sess else "dev_desktop_token"

        api_base = self._get_api_base()
        ws_url = api_base.replace("http://", "ws://").replace("https://", "wss://") + "/v1/signaling"

        # Fetch ephemeral TURN credentials if available
        ice_servers_json = "[]"
        try:
            turn_url = f"{api_base}/v1/sessions/{session_id}/turn-credentials"
            req = urllib.request.Request(
                turn_url,
                data=json.dumps({"token": token}).encode('utf-8'),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                turn_data = json.loads(resp.read().decode('utf-8'))
                ice_servers = turn_data.get("iceServers", [])
                ice_servers_json = json.dumps(ice_servers)
        except Exception as e:
            logger.debug(f"TURN credentials fetch: {e}")

        cmd = [
            python_bin,
            sender_script,
            "--signaling-url", ws_url,
            "--session-id", session_id,
            "--token", token,
            "--permission", permission,
            "--fps", "45",
            "--ice-servers", ice_servers_json
        ]

        sender_log_file = None
        try:
            base_dir = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), "MirrorDroid", "logs")
            os.makedirs(base_dir, exist_ok=True)
            sender_log_file = open(os.path.join(base_dir, "desktop_sender.log"), "a", encoding="utf-8")
        except Exception:
            sender_log_file = None

        try:
            self._sender_proc = subprocess.Popen(
                cmd,
                cwd=sender_dir,
                stdout=sender_log_file or subprocess.DEVNULL,
                stderr=sender_log_file or subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
        finally:
            if sender_log_file is not None:
                try:
                    sender_log_file.close()
                except Exception:
                    pass

        try:
            self._active_session_id = session_id
            self._active_permission = permission

            # Show persistent streaming banner
            perm_label = "Kontrol Penuh" if permission == "control" else "Lihat Saja"
            self.lbl_banner_text.setText(f"🔴 TRANSMISI AKTIF: Layar Laptop Di-stream ke HP (Mode: {perm_label})")
            self.banner_streaming.setVisible(True)

            self.btn_start_tx.setEnabled(False)
            self.btn_stop_tx.setEnabled(True)
            self.lbl_status.setText(f"🟢 Transmisi Aktif (Mode: {perm_label})")
            self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #3fb950;")
            self.lbl_details.setText(f"Sesi: {session_id[:8]}... Smartphone terhubung.")

            logger.info(f"Desktop sender started for session {session_id} with permission {permission}")
        except Exception as e:
            logger.error(f"Failed to launch desktop sender: {e}")
            QMessageBox.critical(self, "Gagal Memulai Transmisi", str(e))

    def _start_transmission(self):
        """Starts manual transmission session."""
        if not self._ensure_signaling_server_running():
            QMessageBox.critical(self, "Server Tidak Siap", "Server signaling belum siap di port 8080.")
            return

        sess = self.auth_manager.get_session()
        if not sess:
            # Auto-enable dev session if not authenticated
            self.auth_manager.set_dev_session()
            self._update_auth_ui()

        # Generate local manual session
        import uuid
        manual_session_id = str(uuid.uuid4())
        self._start_desktop_sender_for_session(manual_session_id, "control")

    def _stop_transmission(self):
        """Safely terminates desktop sender, revokes session, and hides banner."""
        if self._sender_proc:
            try:
                self._sender_proc.terminate()
            except Exception:
                pass
            self._sender_proc = None

        if self._active_session_id:
            sess = self.auth_manager.get_session()
            if sess:
                api_base = self._get_api_base()
                try:
                    url = f"{api_base}/v1/sessions/{self._active_session_id}"
                    req = urllib.request.Request(
                        url,
                        data=json.dumps({"token": sess.get("token")}).encode('utf-8'),
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {sess.get('token')}"},
                        method="DELETE"
                    )
                    urllib.request.urlopen(req, timeout=3)
                except Exception:
                    pass
            self._active_session_id = None

        self.banner_streaming.setVisible(False)
        self.btn_start_tx.setEnabled(True)
        self.btn_stop_tx.setEnabled(False)
        self.lbl_status.setText("● Status Transmisi: Tidak Aktif")
        self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #8b949e;")
        self.lbl_details.setText("Transmisi dihentikan. Layar laptop tidak lagi dibagikan ke HP.")
        logger.info("Transmission terminated cleanly.")

    def _copy_link(self):
        clipboard = QApplication.clipboard()
        if clipboard:
            self.local_ip = get_local_ip()
            url = self._get_share_url(auto_quick=True)
            clipboard.setText(url)
            mode_note = "Link Global (Internet)" if self._global_url else f"Link Wi-Fi ({self.local_ip})"
            QMessageBox.information(self, f"{mode_note} Tersalin", f"Buka link ini di browser HP (langsung auto-login):\n\n{url}")

    def shutdown_service(self):
        """Terminates active stream, tunnel, timers, and owned local signaling server cleanly."""
        self._heartbeat_timer.stop()
        self._pair_poll_timer.stop()
        self._net_refresh_timer.stop()
        if getattr(self, "_sender_proc", None) and self._sender_proc.poll() is None:
            self._stop_transmission()
        self.tunnel_manager.stop()
        self._global_url = None
        if getattr(self, "_signaling_proc", None) and self._signaling_proc.poll() is None:
            try:
                self._signaling_proc.terminate()
                self._signaling_proc.wait(timeout=2)
            except Exception:
                try:
                    self._signaling_proc.kill()
                except Exception:
                    pass
            self._signaling_proc = None

    def closeEvent(self, event):
        if self.embedded:
            super().closeEvent(event)
            return
        # Do not kill active transmission on dialog close, but warn user if streaming
        is_streaming = bool(self._sender_proc and self._sender_proc.poll() is None)
        if is_streaming:
            reply = QMessageBox.question(
                self,
                "Transmisi Masih Aktif",
                "Layar laptop sedang dibagikan ke smartphone.\nApakah Anda ingin menghentikan transmisi?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._stop_transmission()
            else:
                super().closeEvent(event)
                return

        self._heartbeat_timer.stop()
        self._pair_poll_timer.stop()
        self._net_refresh_timer.stop()
        self.tunnel_manager.stop()
        self._global_url = None
        super().closeEvent(event)
