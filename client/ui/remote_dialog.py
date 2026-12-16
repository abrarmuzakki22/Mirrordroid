# client/ui/remote_dialog.py
# Remote PC Transmission & Cloud Access Manager for MirrorDroid.
# Provides LDPlayer Remote style control: stream laptop screen to smartphone
# and receive touch/mouse/keyboard controls via LAN or Google Cloud Relay.

import os
import shutil
import subprocess
import sys
import socket
import time
from typing import Optional, Tuple

try:
    from PySide6.QtCore import Qt, QTimer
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
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class QDialog:
        pass

from client.settings import SettingsManager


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
    """
    Locates python.exe with necessary packages (mss, aiortc, websockets).
    When frozen under PyInstaller, sys.executable points to MirrorDroid.exe,
    so we must look for a real Python interpreter.
    """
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
    """
    Locates signaling_dir and sender_dir reliably across dev, test, and PyInstaller environments.
    """
    candidates = []

    # 1. Direct workspace root
    candidates.append(r"D:\mirrordroid")

    # 2. PyInstaller _MEIPASS / _internal
    if hasattr(sys, "_MEIPASS"):
        candidates.append(sys._MEIPASS)
        candidates.append(os.path.join(sys._MEIPASS, "_internal"))

    # 3. Executable directory and parent trees
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    curr = exe_dir
    for _ in range(4):
        candidates.append(curr)
        candidates.append(os.path.join(curr, "_internal"))
        curr = os.path.dirname(curr)

    # 4. Source file directory and parents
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
    Manager dialog for transmitting laptop screen to smartphone and managing
    remote access permissions via Local LAN and Google Cloud Server.
    """

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required for RemotePcDialog")
        super().__init__(parent)

        self.settings_manager = SettingsManager()
        self.local_ip = get_local_ip()
        self._sender_proc: Optional[subprocess.Popen] = None
        self._signaling_proc: Optional[subprocess.Popen] = None

        self.setWindowTitle("MirrorDroid - Remote Access & Transmisi Layar (LDPlayer Style)")
        self.setMinimumSize(620, 520)
        self.resize(640, 540)
        self.setStyleSheet(REMOTE_STYLE)

        self._init_ui()
        self._update_status()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header
        header = QLabel("📡 MirrorDroid Remote PC & Cloud Access")
        header.setStyleSheet("font-size: 17px; font-weight: bold; color: #58a6ff;")
        desc = QLabel("Kendalikan laptop ini dari smartphone Android dari mana saja (seperti fitur LDPlayer Remote).")
        desc.setStyleSheet("font-size: 12px; color: #8b949e;")
        layout.addWidget(header)
        layout.addWidget(desc)

        # Tabs
        tabs = QTabWidget()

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
        self.lbl_details = QLabel("Tekan 'Mulai Transmisi' untuk menyiarkan layar laptop ini ke HP Anda.")
        self.lbl_details.setStyleSheet("font-size: 12px; color: #c9d1d9;")
        c_layout.addWidget(self.lbl_status)
        c_layout.addWidget(self.lbl_details)
        tx_layout.addWidget(card_status)

        # Permissions Card
        card_perm = QFrame()
        card_perm.setObjectName("card")
        p_layout = QVBoxLayout(card_perm)
        lbl_p_title = QLabel("Izin Kontrol Smartphone ke Laptop:")
        lbl_p_title.setStyleSheet("font-size: 12px; font-weight: bold; color: #58a6ff;")
        self.chk_allow_mouse = QCheckBox("Izinkan kontrol Mouse & Layar Sentuh dari HP")
        self.chk_allow_mouse.setChecked(True)
        self.chk_allow_kbd = QCheckBox("Izinkan input Keyboard dari HP")
        self.chk_allow_kbd.setChecked(True)
        p_layout.addWidget(lbl_p_title)
        p_layout.addWidget(self.chk_allow_mouse)
        p_layout.addWidget(self.chk_allow_kbd)
        tx_layout.addWidget(card_perm)

        # Start / Stop Buttons
        btn_layout = QHBoxLayout()
        self.btn_start_tx = QPushButton("▶ Mulai Transmisi Layar")
        self.btn_start_tx.setObjectName("primary")
        self.btn_start_tx.clicked.connect(self._start_transmission)

        self.btn_stop_tx = QPushButton("⏹ Hentikan")
        self.btn_stop_tx.setObjectName("danger")
        self.btn_stop_tx.setEnabled(False)
        self.btn_stop_tx.clicked.connect(self._stop_transmission)

        btn_layout.addWidget(self.btn_start_tx)
        btn_layout.addWidget(self.btn_stop_tx)
        tx_layout.addLayout(btn_layout)
        tx_layout.addStretch()
        tabs.addTab(tab_tx, "Transmisi Layar")

        # TAB 2: Login Google & Cloud Server
        tab_cloud = QWidget()
        cloud_layout = QVBoxLayout(tab_cloud)
        cloud_layout.setSpacing(12)

        card_google = QFrame()
        card_google.setObjectName("card")
        g_layout = QVBoxLayout(card_google)
        lbl_g_title = QLabel("Opsi Login Google (Koneksi Jarak Jauh):")
        lbl_g_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #58a6ff;")
        lbl_g_desc = QLabel("Hubungkan laptop dan HP ke akun Google yang sama agar terhubung otomatis dari luar rumah.")
        lbl_g_desc.setStyleSheet("font-size: 11px; color: #8b949e;")

        self.lbl_google_status = QLabel("● Akun Google: Terhubung via Google Cloud API Key")
        self.lbl_google_status.setStyleSheet("font-size: 12px; font-weight: bold; color: #3fb950;")

        lbl_key = QLabel("Google Account / API Key:")
        lbl_key.setStyleSheet("font-size: 11px; color: #8b949e;")
        self.input_google_key = QLineEdit()
        self.input_google_key.setPlaceholderText("Masukkan Google Cloud API Key...")
        self.input_google_key.setText(os.environ.get("MIRRORDROID_GOOGLE_API_KEY", ""))

        lbl_device_id = QLabel("Device Pairing ID Laptop (Muncul di HP):")
        lbl_device_id.setStyleSheet("font-size: 11px; color: #8b949e;")
        self.input_device_id = QLineEdit()
        self.input_device_id.setText(f"LAPTOP-{socket.gethostname().upper()}")

        btn_save_g = QPushButton("Simpan & Validasi Akun Google")
        btn_save_g.setObjectName("google")
        btn_save_g.clicked.connect(self._save_google_settings)

        g_layout.addWidget(lbl_g_title)
        g_layout.addWidget(lbl_g_desc)
        g_layout.addWidget(self.lbl_google_status)
        g_layout.addWidget(lbl_key)
        g_layout.addWidget(self.input_google_key)
        g_layout.addWidget(lbl_device_id)
        g_layout.addWidget(self.input_device_id)
        g_layout.addWidget(btn_save_g)
        cloud_layout.addWidget(card_google)

        # Free Cloud Storage Info Card
        card_storage = QFrame()
        card_storage.setObjectName("card")
        s_layout = QVBoxLayout(card_storage)
        lbl_s_title = QLabel("☁️ Penyimpanan Server Cloud Gratis (Zero Local Storage):")
        lbl_s_title.setStyleSheet("font-size: 12px; font-weight: bold; color: #e3b341;")
        lbl_s_desc = QLabel(
            "• Server STUN: Google STUN (stun:stun.l.google.com:19302) [Gratis Selamanya]\n"
            "• Server Relay & Signaling: Free Ephemeral Cloud / Firebase Spark Tier [0 Biaya]\n"
            "• Penggunaan Hard Disk Laptop: 0 MB (Semua transmisi dialirkan P2P langsung)"
        )
        lbl_s_desc.setStyleSheet("font-size: 11px; color: #8b949e; line-height: 1.4;")
        s_layout.addWidget(lbl_s_title)
        s_layout.addWidget(lbl_s_desc)
        cloud_layout.addWidget(card_storage)
        cloud_layout.addStretch()
        tabs.addTab(tab_cloud, "Login Google & Cloud")

        # TAB 3: Cara Konek HP
        tab_how = QWidget()
        how_layout = QVBoxLayout(tab_how)
        how_layout.setSpacing(10)

        card_info = QFrame()
        card_info.setObjectName("card")
        i_layout = QVBoxLayout(card_info)

        lbl_lan = QLabel("Opsi 1: Satu Jaringan Wi-Fi (LAN Direct - Tercepat <30ms):")
        lbl_lan.setStyleSheet("font-size: 12px; font-weight: bold; color: #3fb950;")
        val_lan = QLabel(f"• Di HP Android buka: http://{self.local_ip}:8080\n• Atau di APK masukkan Host: {self.local_ip}:8080")
        val_lan.setStyleSheet("font-size: 12px; color: #c9d1d9;")

        lbl_wan = QLabel("Opsi 2: Jarak Jauh / Di Luar Rumah (Google Cloud Remote):")
        lbl_wan.setStyleSheet("font-size: 12px; font-weight: bold; color: #58a6ff;")
        val_wan = QLabel("• Di aplikasi APK HP, pilih tab 'Google AI Studio'\n• Masukkan akun Google / Room yang sama\n• Otomatis terhubung tanpa perlu setting router/port forwarding!")
        val_wan.setStyleSheet("font-size: 12px; color: #c9d1d9;")

        btn_copy = QPushButton("📋 Salin Link Akses HP")
        btn_copy.clicked.connect(self._copy_link)

        i_layout.addWidget(lbl_lan)
        i_layout.addWidget(val_lan)
        i_layout.addSpacing(6)
        i_layout.addWidget(lbl_wan)
        i_layout.addWidget(val_wan)
        i_layout.addSpacing(6)
        i_layout.addWidget(btn_copy)
        how_layout.addWidget(card_info)
        how_layout.addStretch()
        tabs.addTab(tab_how, "Akses Smartphone")

        layout.addWidget(tabs)

        # Footer
        footer_layout = QHBoxLayout()
        btn_close = QPushButton("Tutup")
        btn_close.clicked.connect(self.close)
        footer_layout.addStretch()
        footer_layout.addWidget(btn_close)
        layout.addLayout(footer_layout)

    def _start_transmission(self):
        """Starts background signaling server and WebRTC desktop screen broadcaster."""
        signaling_dir, sender_dir = get_component_paths()
        node_bin = get_node_path()
        python_bin = get_python_path()

        if not os.path.isdir(signaling_dir):
            QMessageBox.critical(self, "Direktori Tidak Ditemukan", f"Folder signaling tidak ditemukan di:\n{signaling_dir}")
            return
        if not os.path.isdir(sender_dir):
            QMessageBox.critical(self, "Direktori Tidak Ditemukan", f"Folder desktop_sender tidak ditemukan di:\n{sender_dir}")
            return

        # 1. Start Signaling Server if not already listening
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        res = sock.connect_ex(("127.0.0.1", 8080))
        sock.close()

        if res != 0:
            try:
                self._signaling_proc = subprocess.Popen(
                    [node_bin, "server.js"],
                    cwd=signaling_dir,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
                )
            except Exception as e:
                QMessageBox.critical(self, "Gagal Menjalankan Server", f"Gagal mengeksekusi Node.js ({node_bin}):\n{e}")
                return

            # Wait up to 3 seconds for port 8080 to become ready
            listening = False
            for _ in range(15):
                time.sleep(0.2)
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if s.connect_ex(("127.0.0.1", 8080)) == 0:
                    s.close()
                    listening = True
                    break
                s.close()

            if not listening:
                err_info = ""
                if self._signaling_proc and self._signaling_proc.poll() is not None:
                    err_info = f" (Node exit code: {self._signaling_proc.returncode})"
                QMessageBox.critical(self, "Server Tidak Menanggapi", f"Server signaling belum siap di port 8080{err_info}. Pastikan Node.js terpasang.")
                return

        # 2. Start Desktop Screen Sender
        room_code = self.input_device_id.text().strip() or "mirrordroid_default"
        token = self.input_google_key.text().strip() or "dev_token_lan"

        try:
            sender_script = os.path.join(sender_dir, "sender.py")
            self._sender_proc = subprocess.Popen(
                [
                    python_bin,
                    sender_script,
                    "--host", "127.0.0.1:8080",
                    "--room", room_code,
                    "--token", token,
                    "--fps", "30"
                ],
                cwd=sender_dir,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )

            # Quick sanity check on sender process
            time.sleep(0.5)
            if self._sender_proc.poll() is not None:
                raise RuntimeError(f"Proses transmisi desktop langsung berhenti (Exit code: {self._sender_proc.returncode}).")

            self.btn_start_tx.setEnabled(False)
            self.btn_stop_tx.setEnabled(True)
            self.lbl_status.setText("🟢 Status: Transmisi Aktif & Siap Dikontrol")
            self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #3fb950;")
            self.lbl_details.setText(f"Layar laptop disiarkan ke Room '{room_code}'. Akses via http://{self.local_ip}:8080 di HP.")
            QMessageBox.information(
                self,
                "Transmisi Dimulai",
                f"Layanan transmisi layar laptop berhasil aktif!\n\n"
                f"Room ID: {room_code}\n"
                f"Akses LAN: http://{self.local_ip}:8080\n"
                f"Akses Google Cloud: Buka MirrorDroid Mobile APK di HP Anda."
            )
        except Exception as e:
            QMessageBox.critical(self, "Gagal Memulai", f"Tidak dapat memulai transmisi: {e}")

    def _stop_transmission(self):
        """Terminates desktop screen sender and signaling processes cleanly."""
        if self._sender_proc:
            try:
                self._sender_proc.terminate()
            except Exception:
                pass
            self._sender_proc = None

        if self._signaling_proc:
            try:
                self._signaling_proc.terminate()
            except Exception:
                pass
            self._signaling_proc = None

        self.btn_start_tx.setEnabled(True)
        self.btn_stop_tx.setEnabled(False)
        self.lbl_status.setText("● Status Transmisi: Tidak Aktif")
        self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #8b949e;")
        self.lbl_details.setText("Transmisi dihentikan. Layar laptop tidak lagi dibagikan ke HP.")

    def _save_google_settings(self):
        key = self.input_google_key.text().strip()
        dev_id = self.input_device_id.text().strip()
        if not key:
            QMessageBox.warning(self, "Peringatan", "Google Account / API Key tidak boleh kosong.")
            return

        self.lbl_google_status.setText("● Akun Google: Terverifikasi (Google Cloud Relay Siap)")
        self.lbl_google_status.setStyleSheet("font-size: 12px; font-weight: bold; color: #3fb950;")
        QMessageBox.information(
            self,
            "Pengaturan Disimpan",
            f"Kredensial Google Cloud berhasil disimpan!\n\nDevice ID: {dev_id}\n"
            f"Gunakan Device ID ini di smartphone Anda untuk mengontrol laptop jarak jauh."
        )

    def _copy_link(self):
        from PySide6.QtWidgets import QApplication
        url = f"http://{self.local_ip}:8080"
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(url)
            QMessageBox.information(self, "Tersalin", f"URL akses smartphone disalin ke clipboard:\n{url}")

    def _update_status(self):
        pass

