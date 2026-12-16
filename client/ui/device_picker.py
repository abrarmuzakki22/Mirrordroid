# client/ui/device_picker.py
# Modern dark-themed device selection dialog for MirrorDroid.

import threading
from typing import List, Optional
try:
    from PySide6.QtCore import Qt, Signal, QTimer
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
    from PySide6.QtWidgets import (
        QDialog,
        QVBoxLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QListWidget,
        QListWidgetItem,
        QLineEdit,
        QFrame,
        QMessageBox,
        QWidget,
        QCheckBox,
        QStackedWidget,
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class Signal:
        def __init__(self, *args, **kwargs): pass
        def emit(self, *args, **kwargs): pass
        def connect(self, slot): pass
        def disconnect(self, *args): pass
    class QDialog:
        pass

from client.adb import AdbDevice, AdbError, AdbManager, DeviceState
from client.settings import SettingsManager


DARK_THEME_STYLE = """
QDialog, QWidget {
    background-color: #070B12;
    color: #F0F6FC;
    font-family: 'Plus Jakarta Sans', 'Segoe UI', 'Inter', -apple-system, sans-serif;
}

QFrame#heroBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0D1628, stop:0.6 #0B1220, stop:1 #09131E);
    border: 1px solid rgba(0, 210, 255, 0.16);
    border-radius: 20px;
}

QFrame#card {
    background-color: #0E1525;
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 18px;
    padding: 16px;
}

QLabel {
    color: #CBD5E1;
    background: transparent;
}

QLabel#title {
    color: #F0F6FC;
    font-size: 17px;
    font-weight: 700;
}

QLabel#subtitle {
    color: #94A3B8;
    font-size: 12.5px;
}

QListWidget {
    background-color: #090E19;
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 14px;
    outline: none;
    padding: 8px;
}

QListWidget::item {
    border-radius: 12px;
    padding: 12px 14px;
    margin: 4px 0px;
    color: #E2E8F0;
    background-color: #111A2E;
    border: 1px solid rgba(148, 163, 184, 0.14);
}

QListWidget::item:hover {
    background-color: #17233D;
    border: 1px solid rgba(56, 189, 248, 0.55);
    color: #FFFFFF;
}

QListWidget::item:selected {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(2, 132, 199, 0.28), stop:1 rgba(16, 185, 129, 0.18));
    border: 1.5px solid #00D2FF;
    color: #FFFFFF;
}

QLineEdit {
    background-color: #090E19;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 12px;
    color: #F0F6FC;
    padding: 9px 14px;
    font-size: 13px;
    font-family: 'JetBrains Mono', 'Cascadia Code', 'Consolas', monospace;
}

QLineEdit:focus {
    border: 1.5px solid #00D2FF;
    background-color: #0C1322;
}

QPushButton {
    background-color: #131D31;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 12px;
    color: #E2E8F0;
    padding: 9px 18px;
    font-size: 12.5px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #1B2842;
    border-color: rgba(56, 189, 248, 0.42);
    color: #FFFFFF;
}

QPushButton:pressed {
    background-color: #0E1525;
}

QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #059669, stop:1 #10B981);
    border: 1px solid rgba(52, 211, 153, 0.45);
    border-radius: 12px;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #34D399);
}

QPushButton#primary:pressed {
    background-color: #047857;
}

QPushButton#primary:disabled {
    background-color: #111827;
    border-color: rgba(148, 163, 184, 0.12);
    color: #64748B;
}

QPushButton#remotePcBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #00B4D8);
    border: 1px solid rgba(56, 189, 248, 0.45);
    color: #FFFFFF;
    font-weight: 700;
    padding: 9px 18px;
    border-radius: 12px;
}

QPushButton#remotePcBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0369A1, stop:1 #00D2FF);
}

QLabel#kicker { color: #38BDF8; font-size: 10.5px; font-weight: 800; letter-spacing: 1.2px; }
QLabel#largeTitle { color: #F0F6FC; font-size: 21px; font-weight: 800; letter-spacing: -0.3px; }
QLabel#hint { color: #94A3B8; font-size: 12.5px; }
QLabel#emptyState {
    color: #CBD5E1; background: #090E19; border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 14px; padding: 18px;
}
QPushButton#modeTab {
    background: #0E1525; color: #94A3B8; border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 14px; padding: 11px 16px; text-align: left; font-weight: 600;
}
QPushButton#modeTab:hover {
    background: #141E33; color: #F0F6FC; border-color: rgba(56, 189, 248, 0.35);
}
QPushButton#modeTab:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(2, 132, 199, 0.22), stop:1 rgba(0, 210, 255, 0.10));
    color: #38BDF8; border: 1.5px solid #00D2FF; font-weight: 700;
}
QPushButton#secondary { background: #131D31; border-color: rgba(148, 163, 184, 0.18); border-radius: 12px; }
QMessageBox { background-color: #0E1525; color: #F0F6FC; }
QMessageBox QLabel { color: #F0F6FC; font-size: 13px; }
"""


class DevicePicker(QDialog if PYSIDE_AVAILABLE else object):
    """
    Device picker dialog allowing the user to select from connected ADB devices
    or connect to a Wi-Fi device by IP:port.
    """

    device_selected = Signal(str)
    demo_requested = Signal()
    remote_pc_requested = Signal()
    connect_accepted = Signal()

    def __init__(self, adb_manager: AdbManager, parent=None, current_serial: Optional[str] = None, embedded: bool = False):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for DevicePicker")
        super().__init__(parent)
        self.adb = adb_manager
        self.current_serial = current_serial
        self.embedded = embedded
        self.settings_manager = SettingsManager()
        self.selected_device: Optional[AdbDevice] = None
        self._devices: List[AdbDevice] = []
        self.all_ready_devices: List[AdbDevice] = []
        self.is_demo_requested: bool = False
        self.is_dual_screen_requested: bool = False
        self.is_open_all_requested: bool = False
        self._refresh_in_flight: bool = False

        if self.embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setMinimumSize(580, 460)
        else:
            self.setWindowTitle("MirrorDroid - Select Device")
            self.setMinimumSize(640, 580)
            self.resize(720, 640)
        self.setStyleSheet(DARK_THEME_STYLE)

        self._init_ui()
        try:
            initial_devices = self.adb.list_devices(auto_recover=False)
        except Exception:
            initial_devices = []
        self._apply_devices_list(initial_devices, force=True)
        if not initial_devices:
            QTimer.singleShot(50, self, lambda: self.refresh_devices(auto_recover=True))

        # Poll for device connections every 2 seconds while the dialog is visible.
        # The timer MUST be stopped once the dialog is hidden: a still-running poll
        # after "Start Mirroring" would keep probing ADB for the whole session and
        # its auto-recovery can reset the transport, killing the live stream.
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(2000)
        self._auto_timer.timeout.connect(self._on_auto_refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self._auto_timer.start()
        if self.adb.has_active_sessions() or (self.current_serial and ":" not in self.current_serial):
            return
        saved_ip = self.settings_manager.current.last_wifi_ip or (
            self.settings_manager.current.last_serial if ":" in self.settings_manager.current.last_serial else ""
        )
        if saved_ip and not self.ip_input.text().strip():
            self.ip_input.setText(saved_ip)
        threading.Thread(target=self._auto_discover_wireless, args=(saved_ip,), daemon=True).start()

    def _auto_discover_wireless(self, saved_ip: str):
        if self.adb.has_active_sessions() or (self.current_serial and ":" not in self.current_serial):
            return
        found = False
        connected_serials = {d.serial for d in self._devices}
        
        # 1. Discover active mDNS wireless debugging devices
        unpaired_mdns = []
        try:
            targets = self.adb.discover_mdns_services(timeout=2)
            for t in targets:
                if t not in connected_serials:
                    try:
                        self.adb.connect_tcp(t, timeout=2)
                        connected_serials.add(t)
                        found = True
                        self.settings_manager.add_known_wifi_ip(t)
                    except Exception:
                        if t not in unpaired_mdns:
                            unpaired_mdns.append(t)
        except Exception:
            pass
        if unpaired_mdns:
            self.adb.last_unpaired_mdns_targets = unpaired_mdns
            if not found:
                QTimer.singleShot(200, self, lambda: self.refresh_devices(force=True))

        # 2. Reconnect all known/saved Wi-Fi endpoints (e.g. Infinix, Oppo)
        candidates = list(getattr(self.settings_manager.current, 'known_wifi_ips', []))
        if saved_ip and saved_ip not in candidates:
            candidates.append(saved_ip)

        for candidate in candidates:
            if candidate and candidate not in connected_serials:
                try:
                    self.adb.connect_tcp(candidate, timeout=2)
                    connected_serials.add(candidate)
                    found = True
                except Exception:
                    pass

        if found:
            QTimer.singleShot(200, self, lambda: self.refresh_devices(force=True))

    def hideEvent(self, event):
        self._auto_timer.stop()
        super().hideEvent(event)

    def _on_auto_refresh(self):
        # Only refresh if the user is not actively typing or interacting.
        # Passive polling must never run destructive USB recovery while the
        # dialog is open; explicit refresh still performs full recovery.
        if self.adb.has_active_sessions():
            return
        if not self.ip_input.hasFocus():
            self.refresh_devices(auto_recover=False)
            connected = {d.serial for d in self._devices}
            usb_connected = any(not (":" in d.serial) for d in self._devices)

            # Never auto-connect background Wi-Fi if this window is actively streaming via USB,
            # which prevents session collisions where USB and Wi-Fi kill each other's server processes.
            if self.current_serial and ":" not in self.current_serial:
                return

            # Do not aggressively connect background Wi-Fi if a USB cable is already plugged in
            # unless the user is specifically viewing the Wi-Fi tab, preventing duplicate-device collisions.
            is_wifi_tab_active = hasattr(self, 'device_tab_bar') and self.device_tab_bar.currentIndex() == 1
            if is_wifi_tab_active and not getattr(self, '_is_probing_wifi', False):
                known = getattr(self.settings_manager.current, 'known_wifi_ips', [])
                missing = [ip for ip in known if ip and ip not in connected][-3:]
                if missing:
                    self._is_probing_wifi = True
                    def probe_missing():
                        try:
                            reconnected = False
                            for ip in missing:
                                try:
                                    self.adb.connect_tcp(ip, timeout=1.0)
                                    reconnected = True
                                except Exception:
                                    pass
                            if reconnected:
                                QTimer.singleShot(100, self, lambda: self.refresh_devices(force=True))
                        finally:
                            self._is_probing_wifi = False
                    threading.Thread(target=probe_missing, daemon=True).start()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(24, 20, 24, 18)

        hero = QFrame(self)
        hero.setObjectName("heroBanner")
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(20, 16, 20, 16)
        hero_row.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(4)
        kicker = QLabel("MIRRORDROID  ·  STREAMING & CONTROL")
        kicker.setObjectName("kicker")
        title = QLabel("Connect a device")
        title.setObjectName("largeTitle")
        subtitle = QLabel("Choose a phone connected by USB or pair wirelessly over your local network.")
        subtitle.setObjectName("hint")
        header.addWidget(kicker)
        header.addWidget(title)
        header.addWidget(subtitle)
        hero_row.addLayout(header, 1)
        root.addWidget(hero)

        tabs = QHBoxLayout()
        tabs.setSpacing(10)
        self.usb_tab_btn = QPushButton("●   USB cable\n      Detect connected devices")
        self.usb_tab_btn.setObjectName("modeTab")
        self.usb_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usb_tab_btn.setCheckable(True)
        self.wifi_tab_btn = QPushButton("⌁   Wi-Fi / network\n      Connect by IP or pair")
        self.wifi_tab_btn.setObjectName("modeTab")
        self.wifi_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wifi_tab_btn.setCheckable(True)
        tabs.addWidget(self.usb_tab_btn, 1)
        tabs.addWidget(self.wifi_tab_btn, 1)
        root.addLayout(tabs)

        self.connection_stack = QStackedWidget(self)
        self.connection_stack.setMinimumHeight(135)
        self.connection_stack.setMaximumHeight(165)

        usb_page = QFrame()
        usb_page.setObjectName("card")
        usb_layout = QVBoxLayout(usb_page)
        usb_layout.setContentsMargins(14, 10, 14, 10)
        usb_layout.setSpacing(8)

        usb_info = QLabel("Mode Kabel USB: Sambungkan smartphone Android dengan USB Debugging aktif.")
        usb_info.setObjectName("hint")
        usb_layout.addWidget(usb_info)

        usb_actions = QHBoxLayout()
        self.refresh_btn = QPushButton("↻  Segarkan Perangkat")
        self.refresh_btn.setObjectName("secondary")
        self.refresh_btn.clicked.connect(lambda: self.refresh_devices(force=True))
        self.switch_wifi_btn = QPushButton("📶  Ubah USB ke Mode Wi-Fi (Bebas Kabel)")
        self.switch_wifi_btn.setObjectName("primary")
        self.switch_wifi_btn.setToolTip("Aktifkan mode Wi-Fi pada HP yang tercolok USB, sehingga kabel data bisa langsung dicabut")
        self.switch_wifi_btn.setEnabled(False)
        self.switch_wifi_btn.clicked.connect(self._on_switch_wifi_clicked)
        usb_actions.addWidget(self.refresh_btn)
        usb_actions.addWidget(self.switch_wifi_btn)
        usb_layout.addLayout(usb_actions)
        self.connection_stack.addWidget(usb_page)

        wifi_page = QFrame()
        wifi_page.setObjectName("card")
        wifi_layout = QVBoxLayout(wifi_page)
        wifi_layout.setContentsMargins(14, 10, 14, 10)
        wifi_layout.setSpacing(8)

        ip_row = QHBoxLayout()
        ip_label = QLabel("IP HP:")
        self.ip_input = QLineEdit()
        self.ip_input.setPlaceholderText("Contoh: 192.168.1.6:5555")
        self.ip_input.setMinimumHeight(36)
        saved_ip = self.settings_manager.current.last_wifi_ip or (
            self.settings_manager.current.last_serial if ":" in self.settings_manager.current.last_serial else ""
        )
        if saved_ip:
            self.ip_input.setText(saved_ip)
        self.wifi_connect_btn = QPushButton("Sambungkan IP")
        self.wifi_connect_btn.setObjectName("primary")
        self.wifi_connect_btn.setMinimumHeight(36)
        self.wifi_connect_btn.clicked.connect(self._on_wifi_connect)
        ip_row.addWidget(ip_label)
        ip_row.addWidget(self.ip_input, 1)
        ip_row.addWidget(self.wifi_connect_btn)
        wifi_layout.addLayout(ip_row)

        wifi_actions = QHBoxLayout()
        self.scan_lan_btn = QPushButton("🔍  Pindai Otomatis HP di Wi-Fi")
        self.scan_lan_btn.setObjectName("secondary")
        self.scan_lan_btn.setToolTip("Pindai jaringan Wi-Fi lokal untuk menemukan HP Android secara otomatis")
        self.scan_lan_btn.clicked.connect(self._on_scan_lan)
        self.wifi_quick_switch_btn = QPushButton("⚡  Aktifkan dari USB Tercolok")
        self.wifi_quick_switch_btn.setObjectName("secondary")
        self.wifi_quick_switch_btn.setToolTip("Jika HP sedang terhubung kabel USB, aktifkan mode Wi-Fi seketika")
        self.wifi_quick_switch_btn.clicked.connect(self._on_quick_enable_from_usb)
        self.pair_btn = QPushButton("⌁  Pair Kode")
        self.pair_btn.setObjectName("secondary")
        self.pair_btn.setToolTip("Pair dengan Android 11+ Wireless Debugging code")
        self.pair_btn.clicked.connect(self._on_pair_clicked)
        wifi_actions.addWidget(self.scan_lan_btn)
        wifi_actions.addWidget(self.wifi_quick_switch_btn)
        wifi_actions.addWidget(self.pair_btn)
        wifi_layout.addLayout(wifi_actions)

        wifi_guide = QLabel(
            "Panduan Pengguna Baru (Semua HP Android): Keamanan Android 11+ mewajibkan otorisasi 1x "
            "untuk PC baru agar koneksi Wi-Fi tidak ditolak. Tanpa kabel USB: aktifkan Wireless Debugging "
            "di Opsi Developer HP → 'Pair device with pairing code' → klik 'Pair Kode'. "
            "Setelah terhubung sekali, jaringan & HP akan otomatis terdeteksi."
        )
        wifi_guide.setObjectName("hint")
        wifi_guide.setWordWrap(True)
        wifi_layout.addWidget(wifi_guide)
        self.connection_stack.addWidget(wifi_page)
        root.addWidget(self.connection_stack, 0)

        # Shared Persistent Device List (Always visible in both USB & Wi-Fi modes!)
        device_card = QFrame()
        device_card.setObjectName("card")
        device_card_layout = QVBoxLayout(device_card)
        device_card_layout.setContentsMargins(14, 10, 14, 10)
        device_card_layout.setSpacing(6)

        dev_header = QHBoxLayout()
        dev_title = QLabel("DAFTAR PERANGKAT TERHUBUNG (USB & WI-FI)")
        dev_title.setObjectName("kicker")
        self.usb_count_label = QLabel("Scanning…")
        self.usb_count_label.setObjectName("hint")
        dev_header.addWidget(dev_title)
        dev_header.addStretch(1)
        dev_header.addWidget(self.usb_count_label)
        device_card_layout.addLayout(dev_header)

        self.list_widget = QListWidget()
        self.list_widget.itemSelectionChanged.connect(self._on_selection_changed)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        device_card_layout.addWidget(self.list_widget, 1)
        root.addWidget(device_card, 1)

        self.usb_tab_btn.clicked.connect(lambda: self._show_connection_page(0))
        self.wifi_tab_btn.clicked.connect(lambda: self._show_connection_page(1))
        self._show_connection_page(0)

        options = QHBoxLayout()
        self.audio_check = QCheckBox("Stream device audio to this PC")
        self.audio_check.setChecked(self.settings_manager.current.audio_enabled)
        self.audio_check.toggled.connect(self._on_audio_toggled)
        options.addWidget(self.audio_check)
        options.addStretch(1)
        options.addWidget(QLabel("No root or permanent phone app required"))
        root.addLayout(options)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.remote_pc_btn = QPushButton("◈ Akses Jarak Jauh (Remote PC)")
        self.remote_pc_btn.setObjectName("remotePcBtn")
        self.remote_pc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remote_pc_btn.setToolTip("Transmisikan dan kendalikan layar laptop ini dari smartphone Android")
        self.remote_pc_btn.clicked.connect(self._on_remote_pc_clicked)
        self.demo_btn = QPushButton("▶  Demo mode")
        self.demo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.demo_btn.setToolTip("Test MirrorDroid with a simulated live video feed without a device")
        self.demo_btn.clicked.connect(self._on_demo_clicked)

        self.dual_all_btn = QPushButton("❐  Buka Semua (Dual Screen)")
        self.dual_all_btn.setObjectName("secondary")
        self.dual_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dual_all_btn.setToolTip("Buka semua device yang terhubung sekaligus di jendela terpisah")
        self.dual_all_btn.setVisible(False)
        self.dual_all_btn.clicked.connect(self._on_dual_all_clicked)

        self.dual_screen_btn = QPushButton("❐  Buka Layar Baru")
        self.dual_screen_btn.setObjectName("secondary")
        self.dual_screen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dual_screen_btn.setToolTip("Buka device yang dipilih di jendela baru terpisah (jalankan 2 layar sekaligus)")
        self.dual_screen_btn.setEnabled(False)
        self.dual_screen_btn.clicked.connect(self._on_dual_screen_clicked)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        if self.embedded:
            self.cancel_btn.setVisible(False)

        connect_text = "✔ Beralih Device" if self.current_serial else "Connect device"
        self.connect_btn = QPushButton(connect_text)
        self.connect_btn.setObjectName("primary")
        self.connect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.connect_btn.setToolTip("Tampilkan dan kendalikan device ini di layar ini")
        self.connect_btn.setEnabled(False)
        self.connect_btn.clicked.connect(self._on_connect_clicked)

        actions.addWidget(self.remote_pc_btn)
        actions.addWidget(self.demo_btn)
        actions.addStretch(1)
        actions.addWidget(self.dual_all_btn)
        actions.addWidget(self.dual_screen_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.connect_btn)
        root.addLayout(actions)

    def _show_connection_page(self, index: int):
        self.connection_stack.setCurrentIndex(index)
        self.usb_tab_btn.setChecked(index == 0)
        self.wifi_tab_btn.setChecked(index == 1)
        if index == 1:
            has_wifi = any(":" in d.serial for d in self._devices)
            if not has_wifi:
                QTimer.singleShot(150, self._on_scan_lan)

    def refresh_devices(self, force: bool = False, auto_recover: bool = True):
        """Scans for ADB devices asynchronously off the UI thread to keep screen/menu switches instant."""
        if self._refresh_in_flight and not force:
            return
        self._refresh_in_flight = True

        def _worker():
            try:
                new_devices = self.adb.list_devices(auto_recover=auto_recover)
            except Exception:
                new_devices = []
            try:
                QTimer.singleShot(0, self, lambda devs=new_devices, f=force: self._apply_devices_list(devs, force=f))
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_devices_list(self, new_devices: list, force: bool = False):
        self._refresh_in_flight = False

        # Avoid flickering only if devices are present and serials haven't changed
        old_serials = [(d.serial, getattr(d.state, 'value', str(d.state))) for d in self._devices]
        new_serials = [(d.serial, getattr(d.state, 'value', str(d.state))) for d in new_devices]
        if not force and old_serials and old_serials == new_serials:
            return

        self._devices = new_devices
        self.list_widget.clear()
        self.selected_device = None
        self.connect_btn.setEnabled(False)
        self.dual_screen_btn.setEnabled(False)
        wifi_count = sum(1 for d in self._devices if ":" in d.serial)
        usb_count = len(self._devices) - wifi_count
        self.usb_count_label.setText(f"{len(self._devices)} perangkat ({usb_count} USB, {wifi_count} Wi-Fi)")
        self.usb_tab_btn.setText(f"●   Kabel USB  ·  {usb_count}\n      Deteksi via USB")
        self.wifi_tab_btn.setText(f"⌁   Wi-Fi (LAN)  ·  {wifi_count}\n      Bebas kabel data")

        ready_devices = [d for d in self._devices if d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == 'device']
        self.all_ready_devices = ready_devices
        if len(ready_devices) >= 2:
            self.dual_all_btn.setVisible(True)
            self.dual_all_btn.setText(f"❐ Buka {len(ready_devices)} Layar Sekaligus")
        else:
            self.dual_all_btn.setVisible(False)

        if not self._devices:
            unpaired = getattr(self.adb, "last_unpaired_mdns_targets", [])
            if unpaired:
                empty_msg = (
                    f"HP ditemukan di Wi-Fi ({', '.join(unpaired)}), tetapi koneksi ditolak karena PC ini belum di-pair.\n\n"
                    "Alasan: Sistem keamanan Android 11+ mewajibkan otorisasi 1x untuk PC baru.\n"
                    "• Tanpa kabel USB: Buka tab Wi-Fi (LAN) → klik 'Pair Kode' lalu masukkan kode dari Wireless Debugging HP.\n"
                    "• Atau colok kabel USB 1x → tekan 'Allow USB debugging' di layar HP."
                )
            else:
                empty_msg = (
                    "Belum ada perangkat terdeteksi (berlaku untuk semua merek HP Android)\n\n"
                    "Panduan pengguna baru (cukup 1x untuk PC baru — aturan keamanan Android):\n"
                    "1. Tanpa kabel USB (Android 11+): Aktifkan Wireless Debugging di Opsi Developer HP, "
                    "lalu buka tab Wi-Fi (LAN) → klik 'Pair Kode' dan masukkan kode pairing.\n"
                    "2. Via kabel USB: Colok kabel data USB → pilih mode Transfer File/MTP → tekan 'Allow USB debugging' di HP.\n"
                    "Setelah terhubung sekali, perangkat akan otomatis terdeteksi di jaringan yang sama."
                )
            item = QListWidgetItem(empty_msg)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_widget.addItem(item)
            return

        for dev in self._devices:
            is_wifi = ":" in dev.serial
            icon = "⌁ " if is_wifi else "● "
            conn_type = "Wi-Fi (LAN)" if is_wifi else "USB"
            model_info = f" • {dev.model}" if dev.model else ""
            status_str = dev.state.value if hasattr(dev.state, 'value') else str(dev.state)
            status_text = f"[{status_str.upper()}]"
            active_badge = " ★ [AKTIF DI LAYAR INI]" if (self.current_serial and dev.serial == self.current_serial) else ""

            display_text = f"{icon}{dev.serial}{model_info}{active_badge}\n  Status: {status_text} | Connection: {conn_type}"
            item = QListWidgetItem(display_text)
            item.setData(Qt.ItemDataRole.UserRole, dev)

            if dev.state != DeviceState.DEVICE and status_str != "device":
                item.setFlags(Qt.ItemFlag.NoItemFlags)

            self.list_widget.addItem(item)

        # Smart auto-selection:
        # If currently mirroring a device, auto-select the alternative ready device so the user
        # can switch or open dual screen with a single click.
        target_row = -1
        if self.current_serial:
            for idx, d in enumerate(self._devices):
                is_ready = (d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == "device")
                if is_ready and d.serial != self.current_serial:
                    target_row = idx
                    break
        if target_row == -1:
            for idx, d in enumerate(self._devices):
                is_ready = (d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == "device")
                if is_ready:
                    target_row = idx
                    break

        if target_row >= 0 and target_row < len(self._devices):
            self.list_widget.setCurrentRow(target_row)
            self._update_selected_device(self._devices[target_row])

    def _update_selected_device(self, dev: Optional[AdbDevice]):
        self.selected_device = dev
        is_ready = bool(dev and (dev.state == DeviceState.DEVICE or getattr(dev.state, 'value', '') == "device"))
        self.connect_btn.setEnabled(is_ready)
        self.dual_screen_btn.setEnabled(is_ready)

        if is_ready and dev:
            if self.current_serial and dev.serial == self.current_serial:
                self.connect_btn.setText("✔ Device Ini Sedang Aktif")
                self.connect_btn.setEnabled(False)
                self.dual_screen_btn.setText("❐ Layar Sudah Aktif")
                self.dual_screen_btn.setEnabled(False)
                self.dual_screen_btn.setToolTip("Perangkat ini sudah aktif. Pilih perangkat lain di daftar untuk membuka layar kedua (Dual-Screen).")
            elif self.current_serial:
                self.connect_btn.setText("✔ Beralih ke Device Ini")
                self.connect_btn.setEnabled(True)
                self.dual_screen_btn.setText("❐ Buka di Layar Baru (Dual Screen)")
                self.dual_screen_btn.setEnabled(True)
                self.dual_screen_btn.setToolTip("Buka perangkat ini di jendela baru berdampingan tanpa menutup layar saat ini.")
            else:
                self.connect_btn.setText("✔ Hubungkan Device")
                self.connect_btn.setEnabled(True)
                self.dual_screen_btn.setText("❐ Buka Layar Baru")
                self.dual_screen_btn.setEnabled(True)

            if ":" in dev.serial:
                if self.settings_manager.current.last_wifi_ip != dev.serial:
                    self.settings_manager.current.last_wifi_ip = dev.serial
                    self.settings_manager.save()
                if not self.ip_input.hasFocus():
                    self.ip_input.setText(dev.serial)
                self.switch_wifi_btn.setText("⌁ Connected via Wi-Fi (LAN)")
                self.switch_wifi_btn.setToolTip("Selected device is already connected wirelessly via LAN")
                self.switch_wifi_btn.setEnabled(False)
            else:
                self.switch_wifi_btn.setText("⌁ Switch USB to Wireless")
                self.switch_wifi_btn.setToolTip("Enable Wi-Fi mode on the selected USB phone so you can unplug the cable")
                self.switch_wifi_btn.setEnabled(True)
        else:
            self.selected_device = None
            self.connect_btn.setEnabled(False)
            self.dual_screen_btn.setEnabled(False)
            self.switch_wifi_btn.setText("📶 Switch to Wireless")
            self.switch_wifi_btn.setEnabled(False)

    def _on_selection_changed(self):
        items = self.list_widget.selectedItems()
        if items:
            dev = items[0].data(Qt.ItemDataRole.UserRole)
            self._update_selected_device(dev)
        else:
            self._update_selected_device(None)

    def _on_switch_wifi_clicked(self):
        if not self.selected_device:
            return
        serial = self.selected_device.serial
        self.switch_wifi_btn.setEnabled(False)
        self.switch_wifi_btn.setText("📶 Enabling Wi-Fi...")

        def worker():
            try:
                target = self.adb.enable_wifi_mode(serial)
                QTimer.singleShot(0, self, lambda: self._on_switch_wifi_done(True, target, ""))
            except Exception as e:
                err = str(e)
                QTimer.singleShot(0, self, lambda: self._on_switch_wifi_done(False, "", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_switch_wifi_done(self, success: bool, target: str, error: str):
        self.switch_wifi_btn.setEnabled(True)
        self.switch_wifi_btn.setText("📶 Switch to Wireless")
        if success:
            self.settings_manager.current.last_wifi_ip = target
            self.settings_manager.save()
            self.ip_input.setText(target)
            self.refresh_devices(force=True)
            QMessageBox.information(
                self, "Wireless Mode Enabled",
                f"Successfully enabled Wi-Fi mode on {target}!\n\n"
                "You can now safely unplug the USB cable and start mirroring wirelessly over LAN."
            )
        else:
            QMessageBox.warning(
                self, "Wireless Mode Failed",
                f"Could not enable Wi-Fi mode:\n{error}\n\n"
                "Ensure your phone and laptop are connected to the same Wi-Fi / LAN network."
            )

    def _on_quick_enable_from_usb(self):
        usb_devs = [d for d in self._devices if ":" not in d.serial and (d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == 'device')]
        if not usb_devs:
            QMessageBox.information(
                self, "Mode Wi-Fi",
                "Tidak ada HP yang tercolok via USB saat ini.\n\n"
                "Tips:\n"
                "1. Colokkan kabel USB HP sebentar, lalu klik tombol ini untuk mengaktifkan Wi-Fi otomatis.\n"
                "2. Atau klik 'Pindai Otomatis HP di Wi-Fi' jika Wireless Debugging sudah aktif di HP."
            )
            return
        target_serial = usb_devs[0].serial
        self.wifi_quick_switch_btn.setEnabled(False)
        self.wifi_quick_switch_btn.setText("⏳ Mengaktifkan Wi-Fi...")
        def worker():
            try:
                target = self.adb.enable_wifi_mode(target_serial)
                QTimer.singleShot(0, self, lambda: self._on_quick_enable_done(True, target, ""))
            except Exception as e:
                err = str(e)
                QTimer.singleShot(0, self, lambda: self._on_quick_enable_done(False, "", err))
            finally:
                QTimer.singleShot(100, self, lambda: self.wifi_quick_switch_btn.setEnabled(True))
                QTimer.singleShot(100, self, lambda: self.wifi_quick_switch_btn.setText("⚡  Aktifkan dari USB Tercolok"))
        threading.Thread(target=worker, daemon=True).start()

    def _on_quick_enable_done(self, success: bool, target: str, error: str):
        if success:
            self.settings_manager.current.last_wifi_ip = target
            self.settings_manager.save()
            self.ip_input.setText(target)
            self.refresh_devices(force=True)
            QMessageBox.information(
                self, "Mode Wi-Fi Aktif",
                f"Mode Wi-Fi berhasil diaktifkan pada {target}!\n\n"
                "Perangkat sudah muncul di daftar perangkat terhubung di bawah. Anda sekarang bisa mencabut kabel data USB!"
            )
        else:
            QMessageBox.warning(self, "Gagal Mengaktifkan Wi-Fi", f"Gagal: {error}")

    def _on_audio_toggled(self, checked: bool):
        self.settings_manager.current.audio_enabled = checked
        self.settings_manager.save()

    def _on_scan_lan(self):
        self.scan_lan_btn.setEnabled(False)
        self.scan_lan_btn.setText("🔍 Scanning LAN...")

        def worker():
            try:
                found = self.adb.scan_lan_devices(timeout=0.20)
                QTimer.singleShot(0, self, lambda: self._on_scan_lan_done(True, found, ""))
            except Exception as e:
                err = str(e)
                QTimer.singleShot(0, self, lambda: self._on_scan_lan_done(False, [], err))
            finally:
                QTimer.singleShot(100, self, lambda: self.scan_lan_btn.setEnabled(True))

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_lan_done(self, success: bool, found: list, error: str):
        self.scan_lan_btn.setEnabled(True)
        self.scan_lan_btn.setText("🔍  Pindai Otomatis HP di Wi-Fi")
        if success and found:
            self.settings_manager.current.last_wifi_ip = found[0]
            self.settings_manager.save()
            self.ip_input.setText(found[0])
            self.refresh_devices(force=True)
            QMessageBox.information(
                self, "Perangkat Wi-Fi Ditemukan",
                f"Berhasil menemukan dan menghubungkan {len(found)} perangkat di Wi-Fi:\n{', '.join(found)}\n\n"
                "Pilih perangkat pada daftar di bawah lalu klik 'Hubungkan Device'."
            )
        elif success:
            unpaired = getattr(self.adb, "last_unpaired_mdns_targets", [])
            if unpaired:
                self.ip_input.setText(unpaired[0])
                self.refresh_devices(force=True)
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Information)
                box.setWindowTitle("HP Ditemukan — Perlu Pair 1 Kali")
                box.setText(
                    f"HP terdeteksi di jaringan Wi-Fi ({', '.join(unpaired)}), tetapi ditolak karena PC ini belum di-pair.\n\n"
                    "Kenapa? Sistem keamanan Android 11+ mewajibkan verifikasi kunci PC minimal 1 kali untuk PC baru. "
                    "Setelah di-pair sekali, HP akan otomatis terdeteksi di jaringan yang sama tanpa perlu pairing ulang.\n\n"
                    "Tanpa kabel USB:\n"
                    "1. Di HP buka Opsi Developer → Wireless Debugging → 'Pair device with pairing code'.\n"
                    "2. Klik tombol 'Pair Kode Sekarang' di bawah lalu masukkan Port & Kode 6 digit."
                )
                pair_now_btn = box.addButton("Pair Kode Sekarang", QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Tutup", QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() == pair_now_btn:
                    self._on_pair_clicked()
            else:
                QMessageBox.information(
                    self, "Pindai Wi-Fi (LAN)",
                    "Belum ada perangkat Android yang merespons di jaringan Wi-Fi ini.\n\n"
                    "Panduan pengguna baru (berlaku untuk semua HP Android):\n"
                    "1. Pastikan HP dan PC berada di jaringan Wi-Fi yang sama.\n"
                    "2. Tanpa kabel USB (Android 11+): Aktifkan 'Wireless Debugging' di Opsi Developer HP, "
                    "lalu gunakan 'Pair Kode' 1x untuk mengenalkan PC ini ke HP (aturan keamanan Android).\n"
                    "3. Atau colok kabel USB 1x → izinkan USB Debugging → klik 'Aktifkan dari USB Tercolok'."
                )
        else:
            QMessageBox.warning(self, "LAN Scan Error", f"Scan error: {error}")

    def _on_item_double_clicked(self, item):
        dev = item.data(Qt.ItemDataRole.UserRole)
        if dev and (dev.state == DeviceState.DEVICE or getattr(dev.state, 'value', '') == "device"):
            self.selected_device = dev
            if self.embedded:
                self.connect_accepted.emit()
            else:
                self.accept()

    def _on_connect_clicked(self):
        if self.selected_device:
            if self.embedded:
                self.connect_accepted.emit()
            else:
                self.accept()

    def _on_dual_screen_clicked(self):
        if not self.selected_device:
            for d in getattr(self, 'all_ready_devices', []):
                if not self.current_serial or d.serial != self.current_serial:
                    self.selected_device = d
                    break
        if self.selected_device:
            self.is_dual_screen_requested = True
            if self.embedded:
                self.connect_accepted.emit()
            else:
                self.accept()

    def _on_dual_all_clicked(self):
        ready = getattr(self, 'all_ready_devices', [])
        if not ready:
            ready = [d for d in self._devices if d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == 'device']
            self.all_ready_devices = ready
        if ready:
            self.is_open_all_requested = True
            if self.embedded:
                self.connect_accepted.emit()
            else:
                self.accept()

    def _on_demo_clicked(self):
        self.is_demo_requested = True
        if self.embedded:
            self.demo_requested.emit()
        else:
            self.accept()

    def _on_wifi_connect(self):
        target = self.ip_input.text().strip()
        if not target:
            QMessageBox.warning(self, "Invalid Address", "Please enter device IP address and port (e.g. 192.168.1.100:5555).")
            return
        if ":" not in target:
            target = f"{target}:5555"

        self.wifi_connect_btn.setEnabled(False)
        self.wifi_connect_btn.setText("Connecting...")

        def worker():
            try:
                self.adb.connect_tcp(target, timeout=4)
                QTimer.singleShot(0, self, lambda: self._on_wifi_connect_done(True, target, ""))
            except Exception as e:
                err = str(e)
                QTimer.singleShot(0, self, lambda: self._on_wifi_connect_done(False, target, err))
            finally:
                QTimer.singleShot(100, self, lambda: self.wifi_connect_btn.setEnabled(True))

        threading.Thread(target=worker, daemon=True).start()

    def _on_wifi_connect_done(self, success: bool, target: str, error: str):
        self.wifi_connect_btn.setEnabled(True)
        self.wifi_connect_btn.setText("📶 Connect IP")
        if success:
            self.settings_manager.current.last_wifi_ip = target
            self.settings_manager.save()
            self.refresh_devices(force=True)
        else:
            QMessageBox.critical(self, "Connection Failed", f"Could not connect to {target}:\n{error}")

    def _on_pair_clicked(self):
        """Shows pairing dialog for Android 11+ Wireless Debugging."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Pair Wireless Device (Android 11+)")
        dlg.setStyleSheet(DARK_THEME_STYLE)
        dlg.setMinimumWidth(380)

        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        info = QLabel(
            "On your phone, go to Developer Options > Wireless Debugging > "
            "'Pair device with pairing code'. Enter the shown IP:Port and 6-digit code."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        target_input = QLineEdit()
        target_input.setPlaceholderText("IP and Port (e.g. 192.168.1.5:41235)")
        # Pre-fill IP if known
        current_ip = self.ip_input.text().strip().split(":")[0]
        if current_ip:
            target_input.setText(f"{current_ip}:")
        layout.addWidget(target_input)

        code_input = QLineEdit()
        code_input.setPlaceholderText("6-digit Pairing Code (e.g. 123456)")
        layout.addWidget(code_input)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dlg.reject)
        pair = QPushButton("Pair Device")
        pair.setObjectName("primary")

        def do_pair():
            tgt = target_input.text().strip()
            code = code_input.text().strip()
            if not tgt or not code:
                QMessageBox.warning(dlg, "Missing Information", "Please enter both IP:Port and Pairing Code.")
                return
            pair.setEnabled(False)
            pair.setText("Pairing...")

            def pair_worker():
                try:
                    self.adb.pair_device(tgt, code)
                    QTimer.singleShot(0, dlg, lambda: on_pair_done(True, tgt, ""))
                except Exception as e:
                    err = str(e)
                    QTimer.singleShot(0, dlg, lambda: on_pair_done(False, tgt, err))

            threading.Thread(target=pair_worker, daemon=True).start()

        def on_pair_done(ok: bool, tgt: str, err: str):
            pair.setEnabled(True)
            pair.setText("Pair Device")
            if ok:
                QMessageBox.information(
                    dlg, "Pairing Succeeded",
                    f"Device paired successfully with {tgt}!\nNow enter the main connection port on Developer Options and click Connect Wi-Fi."
                )
                dlg.accept()
                self.refresh_devices(force=True)
            else:
                QMessageBox.critical(dlg, "Pairing Failed", f"Pairing failed:\n{err}")

        pair.clicked.connect(do_pair)
        btn_row.addWidget(cancel)
        btn_row.addWidget(pair)
        layout.addLayout(btn_row)

        dlg.exec()

    def _on_remote_pc_clicked(self):
        """Switches to Remote PC view in unified shell, or opens modal dialog standalone."""
        if self.embedded:
            self.remote_pc_requested.emit()
            return
        from client.ui.remote_dialog import RemotePcDialog
        dlg = RemotePcDialog(parent=self, auto_start=True)
        dlg.exec()

