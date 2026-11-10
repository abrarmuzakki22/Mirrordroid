# client/ui/remote_dialog.py
# Remote PC Transmission & Cloud Access Manager for MirrorDroid.
# Provides secure Google OIDC remote access, WebRTC desktop screen broadcasting,
# pairing approval workflow, and persistent stream safety controls.

import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional, Tuple, Dict, Any

try:
    from PySide6.QtCore import Qt, QTimer, Signal, QObject
    from PySide6.QtWidgets import (
        QDialog,
        QVBoxLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QLineEdit,
        QCheckBox,
        QFrame,
        QTabWidget,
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

from client.settings import SettingsManager
from client.auth import GoogleAuthManager

logger = logging.getLogger("MirrorDroid.RemoteDialog")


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
    candidates = [
        r"D:\mirrordroid",
    ]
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
    """Detects local LAN IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


REMOTE_STYLE = """
QDialog {
    background-color: #0d1117;
    color: #e6edf3;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
}
QTabWidget::pane {
    border: 1px solid #30363d;
    background: #161b22;
    border-radius: 8px;
}
QTabBar::tab {
    background: #0d1117;
    border: 1px solid #30363d;
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    color: #8b949e;
    font-weight: 600;
    font-size: 12px;
}
QTabBar::tab:selected {
    background: #161b22;
    border-color: #58a6ff;
    color: #58a6ff;
}
QFrame#card {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 14px;
}
QFrame#banner_active {
    background-color: #2e1014;
    border: 2px solid #f85149;
    border-radius: 8px;
    padding: 12px;
}
QLineEdit {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 6px;
    color: #c9d1d9;
    padding: 8px 12px;
    font-size: 13px;
}
QLineEdit:focus {
    border-color: #58a6ff;
}
QPushButton {
    background-color: #21262d;
    border: 1px solid #30363d;
    border-radius: 6px;
    color: #c9d1d9;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #30363d;
    border-color: #8b949e;
}
QPushButton#primary {
    background-color: #238636;
    border: 1px solid #2ea043;
    color: #ffffff;
}
QPushButton#primary:hover {
    background-color: #2ea043;
}
QPushButton#danger {
    background-color: #da3633;
    border: 1px solid #f85149;
    color: #ffffff;
}
QPushButton#google {
    background-color: #1f6feb;
    border: 1px solid #388bfd;
    color: #ffffff;
}
"""


class RemotePcDialog(QDialog if PYSIDE_AVAILABLE else object):
    """
    Manager dialog for transmitting laptop screen to smartphone with Google OIDC,
    presence heartbeats, incoming pairing approval, and emergency stop.
    """

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required for RemotePcDialog")
        super().__init__(parent)

        self.settings_manager = SettingsManager()
        self.auth_manager = GoogleAuthManager()
        self.local_ip = get_local_ip()

        self._sender_proc: Optional[subprocess.Popen] = None
        self._signaling_proc: Optional[subprocess.Popen] = None
        self._active_session_id: Optional[str] = None
        self._active_permission: str = "view"

        # Polling & Heartbeat Timers
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.timeout.connect(self._send_presence_heartbeat)

        self._pair_poll_timer = QTimer(self)
        self._pair_poll_timer.timeout.connect(self._check_pending_pair_requests)

        self.setWindowTitle("MirrorDroid — Akses Jarak Jauh & Transmisi Layar")
        self.setMinimumSize(640, 560)
        self.resize(660, 580)
        self.setStyleSheet(REMOTE_STYLE)

        self._init_ui()
        self._update_auth_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header
        header = QLabel("📡 MirrorDroid Remote Access & Transmisi Layar")
        header.setStyleSheet("font-size: 17px; font-weight: bold; color: #58a6ff;")
        desc = QLabel("Bagikan layar laptop dan kendalikan dari jarak jauh menggunakan autentikasi resmi Google.")
        desc.setStyleSheet("font-size: 12px; color: #8b949e;")
        layout.addWidget(header)
        layout.addWidget(desc)

        # Persistent Streaming Banner (Hidden by default, shown during active streaming)
        self.banner_streaming = QFrame()
        self.banner_streaming.setObjectName("banner_active")
        self.banner_streaming.setVisible(False)
        b_layout = QHBoxLayout(self.banner_streaming)
        b_layout.setContentsMargins(10, 8, 10, 8)

        self.lbl_banner_text = QLabel("🔴 TRANSMISI AKTIF: Layar Laptop Sedang Di-stream ke HP (Mode: Lihat Saja)")
        self.lbl_banner_text.setStyleSheet("font-size: 13px; font-weight: bold; color: #ff7b72;")

        btn_emergency_stop = QPushButton("🚨 Hentikan Sesi Segera")
        btn_emergency_stop.setObjectName("danger")
        btn_emergency_stop.clicked.connect(self._stop_transmission)

        b_layout.addWidget(self.lbl_banner_text, 1)
        b_layout.addWidget(btn_emergency_stop)
        layout.addWidget(self.banner_streaming)

        # Tabs
        self.tabs = QTabWidget()

        # TAB 1: Transmisi & Kontrol
        tab_tx = QWidget()
        tx_layout = QVBoxLayout(tab_tx)
        tx_layout.setSpacing(12)

        # Status Card
        card_status = QFrame()
        card_status.setObjectName("card")
        c_layout = QVBoxLayout(card_status)
        self.lbl_status = QLabel("● Status Transmisi: Tidak Aktif")
        self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #8b949e;")
        self.lbl_details = QLabel("Tekan 'Mulai Transmisi' atau aktifkan Kehadiran Online agar smartphone dapat terhubung.")
        self.lbl_details.setStyleSheet("font-size: 12px; color: #c9d1d9;")
        c_layout.addWidget(self.lbl_status)
        c_layout.addWidget(self.lbl_details)
        tx_layout.addWidget(card_status)

        # Device Presence Card
        card_presence = QFrame()
        card_presence.setObjectName("card")
        pr_layout = QVBoxLayout(card_presence)
        lbl_pr_title = QLabel("Kehadiran Perangkat (Device Presence):")
        lbl_pr_title.setStyleSheet("font-size: 12px; font-weight: bold; color: #58a6ff;")

        dev_id_layout = QHBoxLayout()
        lbl_dev_id = QLabel("Nama / ID Laptop:")
        lbl_dev_id.setStyleSheet("font-size: 12px; color: #8b949e;")
        self.input_device_id = QLineEdit()
        self.input_device_id.setText(f"LAPTOP-{socket.gethostname().upper()}")
        dev_id_layout.addWidget(lbl_dev_id)
        dev_id_layout.addWidget(self.input_device_id, 1)

        self.chk_online_presence = QCheckBox("Aktifkan Kehadiran Online (Izinkan HP mencari laptop ini)")
        self.chk_online_presence.setChecked(False)
        self.chk_online_presence.toggled.connect(self._toggle_presence)

        pr_layout.addWidget(lbl_pr_title)
        pr_layout.addLayout(dev_id_layout)
        pr_layout.addWidget(self.chk_online_presence)
        tx_layout.addWidget(card_presence)

        # Start / Stop Buttons
        btn_layout = QHBoxLayout()
        self.btn_start_tx = QPushButton("▶ Mulai Transmisi Manual")
        self.btn_start_tx.setObjectName("primary")
        self.btn_start_tx.clicked.connect(self._start_transmission)

        self.btn_stop_tx = QPushButton("⏹ Hentikan")
        self.btn_stop_tx.setObjectName("danger")
        self.btn_stop_tx.setEnabled(False)
        self.btn_stop_tx.clicked.connect(self._stop_transmission)

        self.btn_copy_phone_link = QPushButton("📋 Salin Link Web HP")
        self.btn_copy_phone_link.clicked.connect(self._copy_link)

        btn_layout.addWidget(self.btn_start_tx)
        btn_layout.addWidget(self.btn_stop_tx)
        btn_layout.addWidget(self.btn_copy_phone_link)
        tx_layout.addLayout(btn_layout)
        tx_layout.addStretch()
        self.tabs.addTab(tab_tx, "Transmisi Layar")

        # TAB 2: Autentikasi Google
        tab_auth = QWidget()
        auth_layout = QVBoxLayout(tab_auth)
        auth_layout.setSpacing(12)

        card_google = QFrame()
        card_google.setObjectName("card")
        g_layout = QVBoxLayout(card_google)

        lbl_g_title = QLabel("Akun Google Terhubung (Official OIDC):")
        lbl_g_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #58a6ff;")
        lbl_g_desc = QLabel(
            "Menggunakan protokol resmi Google OAuth 2.0 PKCE. Hanya perangkat yang login\n"
            "dengan akun Google yang sama yang dapat menemukan dan meminta koneksi ke laptop ini."
        )
        lbl_g_desc.setStyleSheet("font-size: 11px; color: #8b949e;")

        self.lbl_google_status = QLabel("● Status Akun: Belum Login")
        self.lbl_google_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #e3b341;")

        self.lbl_user_info = QLabel("Silakan login dengan Google untuk mengaktifkan akses jarak jauh.")
        self.lbl_user_info.setStyleSheet("font-size: 12px; color: #8b949e;")

        g_btn_layout = QHBoxLayout()
        self.btn_login_google = QPushButton("🔑 Login dengan Google (Browser)")
        self.btn_login_google.setObjectName("google")
        self.btn_login_google.clicked.connect(self._login_google)

        self.btn_dev_auth = QPushButton("🛠️ Dev Auth (Lokal)")
        self.btn_dev_auth.clicked.connect(self._login_dev)

        self.btn_logout = QPushButton("Sign Out")
        self.btn_logout.setEnabled(False)
        self.btn_logout.clicked.connect(self._logout)

        g_btn_layout.addWidget(self.btn_login_google)
        g_btn_layout.addWidget(self.btn_dev_auth)
        g_btn_layout.addWidget(self.btn_logout)

        g_layout.addWidget(lbl_g_title)
        g_layout.addWidget(lbl_g_desc)
        g_layout.addSpacing(6)
        g_layout.addWidget(self.lbl_google_status)
        g_layout.addWidget(self.lbl_user_info)
        g_layout.addSpacing(8)
        g_layout.addLayout(g_btn_layout)
        auth_layout.addWidget(card_google)

        # Endpoint Configuration Card
        card_endpoint = QFrame()
        card_endpoint.setObjectName("card")
        e_layout = QVBoxLayout(card_endpoint)
        lbl_e_title = QLabel("Server Signaling & Relay:")
        lbl_e_title.setStyleSheet("font-size: 12px; font-weight: bold; color: #58a6ff;")

        ep_row = QHBoxLayout()
        lbl_ep = QLabel("Signaling URL:")
        lbl_ep.setStyleSheet("font-size: 11px; color: #8b949e;")
        self.input_signaling_url = QLineEdit()
        self.input_signaling_url.setText("http://127.0.0.1:8080")
        ep_row.addWidget(lbl_ep)
        ep_row.addWidget(self.input_signaling_url, 1)

        self.lbl_turn_status = QLabel("● Relay Status: STUN Aktif | TURN Fallback Siap jika dikonfigurasi")
        self.lbl_turn_status.setStyleSheet("font-size: 11px; color: #8b949e;")

        e_layout.addWidget(lbl_e_title)
        e_layout.addLayout(ep_row)
        e_layout.addWidget(self.lbl_turn_status)
        auth_layout.addWidget(card_endpoint)
        auth_layout.addStretch()

        self.tabs.addTab(tab_auth, "Akun Google")

        # TAB 3: Akses Mobile Smartphone
        tab_mobile = QWidget()
        m_layout = QVBoxLayout(tab_mobile)
        m_layout.setSpacing(10)

        card_mobile_info = QFrame()
        card_mobile_info.setObjectName("card")
        mi_layout = QVBoxLayout(card_mobile_info)

        lbl_mobile_title = QLabel("Panduan Menghubungkan Smartphone Android:")
        lbl_mobile_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #3fb950;")

        instructions = (
            "1. Di HP Android, buka aplikasi MirrorDroid Mobile (Flutter).\n"
            "2. Login dengan akun Google yang sama dengan laptop ini.\n"
            "3. Daftar laptop yang sedang online akan otomatis muncul di layar HP.\n"
            "4. Tekan nama laptop ini untuk meminta koneksi.\n"
            "5. Pop-up persetujuan akan muncul di layar laptop: pilih 'Lihat Saja' atau 'Izinkan Kontrol'."
        )
        lbl_inst = QLabel(instructions)
        lbl_inst.setStyleSheet("font-size: 12px; color: #c9d1d9; line-height: 1.5;")

        mi_layout.addWidget(lbl_mobile_title)
        mi_layout.addSpacing(6)
        mi_layout.addWidget(lbl_inst)
        m_layout.addWidget(card_mobile_info)
        m_layout.addStretch()
        self.tabs.addTab(tab_mobile, "Aplikasi Android")

        layout.addWidget(self.tabs)

        # Footer
        footer_layout = QHBoxLayout()
        btn_close = QPushButton("Tutup")
        btn_close.clicked.connect(self.close)
        footer_layout.addStretch()
        footer_layout.addWidget(btn_close)
        layout.addLayout(footer_layout)

    def _get_api_base(self) -> str:
        url = self.input_signaling_url.text().strip()
        if not url:
            url = "http://127.0.0.1:8080"
        return url.rstrip('/')

    def _update_auth_ui(self):
        sess = self.auth_manager.get_session()
        if sess:
            dev_badge = " (Mode Dev)" if sess.get("is_dev") else ""
            self.lbl_google_status.setText(f"● Akun: Terhubung{dev_badge}")
            self.lbl_google_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #3fb950;")
            self.lbl_user_info.setText(f"Login sebagai: {sess.get('name')} ({sess.get('email')})")
            self.btn_login_google.setEnabled(False)
            self.btn_dev_auth.setEnabled(False)
            self.btn_logout.setEnabled(True)
        else:
            self.lbl_google_status.setText("● Status Akun: Belum Login")
            self.lbl_google_status.setStyleSheet("font-size: 13px; font-weight: bold; color: #e3b341;")
            self.lbl_user_info.setText("Silakan login dengan Google untuk mengaktifkan akses jarak jauh.")
            self.btn_login_google.setEnabled(True)
            self.btn_dev_auth.setEnabled(True)
            self.btn_logout.setEnabled(False)

    def _login_google(self):
        self.lbl_user_info.setText("Membuka browser untuk Google Sign-In...")
        self.auth_manager.start_oauth_flow(
            on_success=self._on_auth_success,
            on_error=self._on_auth_error
        )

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
        QTimer.singleShot(0, self, self._update_auth_ui)

    def _on_auth_error(self, err_msg: str):
        def show_err():
            self._update_auth_ui()
            QMessageBox.warning(self, "Autentikasi Gagal", err_msg)
        QTimer.singleShot(0, self, show_err)

    def _toggle_presence(self, enabled: bool):
        if enabled:
            if not self.auth_manager.is_authenticated():
                QMessageBox.warning(
                    self,
                    "Login Diperlukan",
                    "Silakan login dengan Google terlebih dahulu sebelum mengaktifkan Kehadiran Online."
                )
                self.chk_online_presence.setChecked(False)
                return

            self._ensure_signaling_server_running()
            self._send_presence_heartbeat()
            self._heartbeat_timer.start(20000)  # Heartbeat every 20s
            self._pair_poll_timer.start(3000)    # Check pair requests every 3s
            logger.info("Presence enabled: Broadcasting device presence and polling pair requests.")
        else:
            self._heartbeat_timer.stop()
            self._pair_poll_timer.stop()
            logger.info("Presence disabled.")

    def _send_presence_heartbeat(self):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        api_base = self._get_api_base()
        dev_id = self.input_device_id.text().strip() or f"LAPTOP-{socket.gethostname().upper()}"
        payload = {
            "deviceId": dev_id,
            "deviceName": f"{socket.gethostname()} (MirrorDroid Desktop)",
            "capabilities": ["screen_share", "remote_control"],
            "token": sess.get("token")
        }

        def _do_req():
            try:
                url = f"{api_base}/v1/devices"
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {sess.get('token')}"}
                )
                with urllib.request.urlopen(req, timeout=4) as resp:
                    pass
            except Exception as e:
                logger.debug(f"Presence heartbeat error: {e}")

        import threading
        threading.Thread(target=_do_req, daemon=True).start()

    def _check_pending_pair_requests(self):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        api_base = self._get_api_base()
        dev_id = self.input_device_id.text().strip()

        def _poll():
            try:
                url = f"{api_base}/v1/pair-requests/pending?deviceId={urllib.parse.quote(dev_id)}"
                req = urllib.request.Request(
                    url,
                    headers={"Authorization": f"Bearer {sess.get('token')}"}
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    requests = data.get("requests", [])
                    if requests:
                        # Take the first pending request
                        first_req = requests[0]
                        QTimer.singleShot(0, self, lambda: self._prompt_pairing_request(first_req))
            except Exception as e:
                logger.debug(f"Pair polling error: {e}")

        import threading
        threading.Thread(target=_poll, daemon=True).start()

    def _prompt_pairing_request(self, req_data: Dict[str, Any]):
        # Temporarily pause polling while dialog is open
        self._pair_poll_timer.stop()

        request_id = req_data.get("requestId")
        mobile_name = req_data.get("mobileName", "Smartphone Android")

        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Permintaan Akses Jarak Jauh")
        msg_box.setText(
            f"📱 <b>{mobile_name}</b> ingin menghubungkan ke laptop ini.<br><br>"
            "Pilih tingkat izin akses yang ingin Anda berikan:"
        )
        btn_view = msg_box.addButton("Lihat Saja (Tanpa Kontrol)", QMessageBox.ButtonRole.ActionRole)
        btn_control = msg_box.addButton("Izinkan Kontrol Penuh", QMessageBox.ButtonRole.AcceptRole)
        btn_reject = msg_box.addButton("Tolak", QMessageBox.ButtonRole.RejectRole)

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

        # Submit decision to signaling backend
        self._submit_pair_decision(request_id, action, permission)

        # Resume polling
        if self.chk_online_presence.isChecked():
            self._pair_poll_timer.start(3000)

    def _submit_pair_decision(self, request_id: str, action: str, permission: str):
        sess = self.auth_manager.get_session()
        if not sess:
            return

        api_base = self._get_api_base()
        payload = {
            "action": action,
            "permission": permission,
            "token": sess.get("token")
        }

        try:
            url = f"{api_base}/v1/pair-requests/{request_id}/decision"
            data = json.dumps(payload).encode('utf-8')
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {sess.get('token')}"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                resp_data = json.loads(resp.read().decode('utf-8'))
                if resp_data.get("status") == "approved":
                    session_id = resp_data.get("sessionId")
                    self._start_desktop_sender_for_session(session_id, permission)
        except Exception as e:
            logger.error(f"Failed to submit pair decision: {e}")

    def _ensure_signaling_server_running(self) -> bool:
        """Starts the local Node.js signaling server if not already running."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        res = sock.connect_ex(("127.0.0.1", 8080))
        sock.close()

        if res == 0:
            return True

        signaling_dir, _ = get_component_paths()
        node_bin = get_node_path()

        if not os.path.isdir(signaling_dir):
            return False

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
            "--fps", "30",
            "--ice-servers", ice_servers_json
        ]

        try:
            self._sender_proc = subprocess.Popen(
                cmd,
                cwd=sender_dir,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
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
            url = f"http://{self.local_ip}:8080"
            clipboard.setText(url)
            QMessageBox.information(self, "Link Tersalin", f"Link web client HP:\n{url}")

    def closeEvent(self, event):
        # Do not kill active transmission on dialog close, but warn user if streaming
        if self._sender_proc and self._sender_proc.poll() is None:
            reply = QMessageBox.question(
                self,
                "Transmisi Masih Aktif",
                "Layar laptop sedang dibagikan ke smartphone.\nApakah Anda ingin menghentikan transmisi?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._stop_transmission()
        super().closeEvent(event)
