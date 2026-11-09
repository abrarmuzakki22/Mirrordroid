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
QDialog {
    background-color: #0c0f14;
    color: #dce2f7;
    font-family: 'Segoe UI', 'Inter', -apple-system, sans-serif;
}

QFrame#card {
    background-color: #12161f;
    border: 1px solid #242b3b;
    border-radius: 8px;
    padding: 14px;
}

QLabel {
    color: #cbd5e1;
}

QLabel#title {
    color: #ffffff;
    font-size: 17px;
    font-weight: 700;
}

QLabel#subtitle {
    color: #8c909f;
    font-size: 12px;
}

QListWidget {
    background-color: #0c0f14;
    border: 1px solid #242b3b;
    border-radius: 8px;
    outline: none;
    padding: 6px;
}

QListWidget::item {
    border-radius: 6px;
    padding: 10px 12px;
    margin: 3px 0px;
    color: #cbd5e1;
    background-color: #12161f;
    border: 1px solid #242b3b;
}

QListWidget::item:hover {
    background-color: #1e2535;
    border: 1px solid #38bdf8;
    color: #ffffff;
}

QListWidget::item:selected {
    background-color: #101923;
    border: 1px solid #00d2ff;
    color: #ffffff;
}

QLineEdit {
    background-color: #0d1117;
    border: 1px solid #242b3b;
    border-radius: 6px;
    color: #f1f5f9;
    padding: 8px 12px;
    font-size: 13px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLineEdit:focus {
    border: 1px solid #00d2ff;
}

QPushButton {
    background-color: #161b26;
    border: 1px solid #242b3b;
    border-radius: 6px;
    color: #cbd5e1;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #1e2535;
    border-color: #3b4760;
    color: #ffffff;
}

QPushButton:pressed {
    background-color: #0c0f14;
}

QPushButton#primary {
    background-color: #22c55e;
    border: 1px solid #16a34a;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#primary:hover {
    background-color: #16a34a;
}

QPushButton#primary:pressed {
    background-color: #15803d;
}

QPushButton#primary:disabled {
    background-color: #161b26;
    border-color: #242b3b;
    color: #475569;
}

QLabel#kicker { color: #8c909f; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
QLabel#largeTitle { color: #ffffff; font-size: 20px; font-weight: 700; }
QLabel#hint { color: #94a3b8; font-size: 12px; }
QLabel#emptyState {
    color: #dce2f7; background: #0c0f14; border: 1px solid #242b3b;
    border-radius: 8px; padding: 18px;
}
QPushButton#modeTab {
    background: #12161f; color: #94a3b8; border: 1px solid #242b3b;
    border-radius: 8px; padding: 10px 14px; text-align: left;
}
QPushButton#modeTab:checked {
    background: #101923; color: #38bdf8; border: 1px solid #00d2ff;
}
QPushButton#secondary { background: #161b26; border-color: #242b3b; }
QFrame#card { border-radius: 8px; }
"""


class DevicePicker(QDialog if PYSIDE_AVAILABLE else object):
    """
    Device picker dialog allowing the user to select from connected ADB devices
    or connect to a Wi-Fi device by IP:port.
    """

    def __init__(self, adb_manager: AdbManager, parent=None, current_serial: Optional[str] = None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for DevicePicker")
        super().__init__(parent)
        self.adb = adb_manager
        self.current_serial = current_serial
        self.settings_manager = SettingsManager()
        self.selected_device: Optional[AdbDevice] = None
        self._devices: List[AdbDevice] = []
        self.all_ready_devices: List[AdbDevice] = []
        self.is_demo_requested: bool = False
        self.is_dual_screen_requested: bool = False
        self.is_open_all_requested: bool = False

        self.setWindowTitle("MirrorDroid - Select Device")
        self.setMinimumSize(640, 580)
        self.resize(720, 640)
        self.setStyleSheet(DARK_THEME_STYLE)

        self._init_ui()
        self.refresh_devices()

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
        saved_ip = self.settings_manager.current.last_wifi_ip or (
            self.settings_manager.current.last_serial if ":" in self.settings_manager.current.last_serial else ""
        )
        if saved_ip and not self.ip_input.text().strip():
            self.ip_input.setText(saved_ip)
        threading.Thread(target=self._auto_discover_wireless, args=(saved_ip,), daemon=True).start()

    def _auto_discover_wireless(self, saved_ip: str):
        found = False
        connected_serials = {d.serial for d in self._devices}
        
        # 1. Discover active mDNS wireless debugging devices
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
                        pass
        except Exception:
            pass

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
        if not self.ip_input.hasFocus():
            self.refresh_devices(auto_recover=False)
            connected = {d.serial for d in self._devices}
            known = getattr(self.settings_manager.current, 'known_wifi_ips', [])
            missing = [ip for ip in known if ip and ip not in connected]
            if missing:
                def probe_missing():
                    reconnected = False
                    for ip in missing:
                        try:
                            self.adb.connect_tcp(ip, timeout=1.5)
                            reconnected = True
                        except Exception:
                            pass
                    if reconnected:
                        QTimer.singleShot(100, self, lambda: self.refresh_devices(force=True))
                threading.Thread(target=probe_missing, daemon=True).start()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(22, 20, 22, 18)

        header = QVBoxLayout()
        header.setSpacing(4)
        kicker = QLabel("MIRRORDROID  /  DEVICE CONNECTION")
        kicker.setObjectName("kicker")
        title = QLabel("Connect a device")
        title.setObjectName("largeTitle")
        subtitle = QLabel("Choose a phone connected by USB or pair over your local network.")
        subtitle.setObjectName("hint")
        header.addWidget(kicker)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        self.usb_tab_btn = QPushButton("▣   USB cable\n      Detect connected devices")
        self.usb_tab_btn.setObjectName("modeTab")
        self.usb_tab_btn.setCheckable(True)
        self.wifi_tab_btn = QPushButton("⌁   Wi-Fi / network\n      Connect by IP or pair")
        self.wifi_tab_btn.setObjectName("modeTab")
        self.wifi_tab_btn.setCheckable(True)
        tabs.addWidget(self.usb_tab_btn, 1)
        tabs.addWidget(self.wifi_tab_btn, 1)
        root.addLayout(tabs)

        self.connection_stack = QStackedWidget(self)
        self.connection_stack.setMinimumHeight(300)

        usb_page = QFrame()
        usb_page.setObjectName("card")
        usb_layout = QVBoxLayout(usb_page)
        usb_layout.setContentsMargins(14, 12, 14, 12)
        usb_layout.setSpacing(9)
        usb_header = QHBoxLayout()
        usb_title = QLabel("USB DEVICES")
        usb_title.setObjectName("kicker")
        self.usb_count_label = QLabel("Scanning…")
        self.usb_count_label.setObjectName("hint")
        usb_header.addWidget(usb_title)
        usb_header.addStretch(1)
        usb_header.addWidget(self.usb_count_label)
        usb_layout.addLayout(usb_header)

        self.list_widget = QListWidget()
        self.list_widget.itemSelectionChanged.connect(self._on_selection_changed)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        usb_layout.addWidget(self.list_widget, 1)

        usb_actions = QHBoxLayout()
        self.refresh_btn = QPushButton("↻  Refresh devices")
        self.refresh_btn.setObjectName("secondary")
        self.refresh_btn.clicked.connect(lambda: self.refresh_devices(force=True))
        self.switch_wifi_btn = QPushButton("⌁  Switch USB to wireless")
        self.switch_wifi_btn.setObjectName("secondary")
        self.switch_wifi_btn.setToolTip("Enable Wi-Fi mode on the selected USB phone so you can unplug the cable")
        self.switch_wifi_btn.setEnabled(False)
        self.switch_wifi_btn.clicked.connect(self._on_switch_wifi_clicked)
        usb_actions.addWidget(self.refresh_btn)
        usb_actions.addWidget(self.switch_wifi_btn)
        usb_layout.addLayout(usb_actions)
        self.connection_stack.addWidget(usb_page)

        wifi_page = QFrame()
        wifi_page.setObjectName("card")
        wifi_layout = QVBoxLayout(wifi_page)
        wifi_layout.setContentsMargins(16, 14, 16, 14)
        wifi_layout.setSpacing(10)
        wifi_title = QLabel("Wireless debugging")
        wifi_title.setObjectName("title")
        wifi_hint = QLabel("Enter the phone’s IP address and ADB port. Android 11+ can also pair with a code.")
        wifi_hint.setObjectName("hint")
        wifi_hint.setWordWrap(True)
        wifi_layout.addWidget(wifi_title)
        wifi_layout.addWidget(wifi_hint)

        ip_row = QHBoxLayout()
        ip_label = QLabel("Device IP")
        self.ip_input = QLineEdit()
        self.ip_input.setPlaceholderText("192.168.1.100:5555")
        self.ip_input.setMinimumHeight(40)
        saved_ip = self.settings_manager.current.last_wifi_ip or (
            self.settings_manager.current.last_serial if ":" in self.settings_manager.current.last_serial else ""
        )
        if saved_ip:
            self.ip_input.setText(saved_ip)
        self.wifi_connect_btn = QPushButton("Connect IP")
        self.wifi_connect_btn.setObjectName("primary")
        self.wifi_connect_btn.setMinimumHeight(40)
        self.wifi_connect_btn.clicked.connect(self._on_wifi_connect)
        ip_row.addWidget(ip_label)
        ip_row.addWidget(self.ip_input, 1)
        ip_row.addWidget(self.wifi_connect_btn)
        wifi_layout.addLayout(ip_row)

        wifi_actions = QHBoxLayout()
        self.scan_lan_btn = QPushButton("⌕  Scan local network")
        self.scan_lan_btn.setObjectName("secondary")
        self.scan_lan_btn.setToolTip("Auto-detect Android devices on the same Wi-Fi / LAN")
        self.scan_lan_btn.clicked.connect(self._on_scan_lan)
        self.pair_btn = QPushButton("⌁  Pair with code")
        self.pair_btn.setObjectName("secondary")
        self.pair_btn.setToolTip("Pair with Android 11+ Wireless Debugging code")
        self.pair_btn.clicked.connect(self._on_pair_clicked)
        wifi_actions.addWidget(self.scan_lan_btn)
        wifi_actions.addWidget(self.pair_btn)
        wifi_layout.addLayout(wifi_actions)
        wifi_layout.addStretch(1)
        pairing_note = QLabel("On Android: Developer options → Wireless debugging → Pair device with pairing code.")
        pairing_note.setObjectName("hint")
        pairing_note.setWordWrap(True)
        wifi_layout.addWidget(pairing_note)
        self.connection_stack.addWidget(wifi_page)
        root.addWidget(self.connection_stack, 1)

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
        self.remote_pc_btn = QPushButton("Remote PC")
        self.remote_pc_btn.setToolTip("Transmisikan dan kendalikan layar laptop ini dari smartphone Android")
        self.remote_pc_btn.clicked.connect(self._on_remote_pc_clicked)
        self.demo_btn = QPushButton("▶  Demo mode")
        self.demo_btn.setToolTip("Test MirrorDroid with a simulated live video feed without a device")
        self.demo_btn.clicked.connect(self._on_demo_clicked)

        self.dual_all_btn = QPushButton("❐  Buka Semua (Dual Screen)")
        self.dual_all_btn.setObjectName("secondary")
        self.dual_all_btn.setToolTip("Buka semua device yang terhubung sekaligus di jendela terpisah")
        self.dual_all_btn.setVisible(False)
        self.dual_all_btn.clicked.connect(self._on_dual_all_clicked)

        self.dual_screen_btn = QPushButton("❐  Buka Layar Baru")
        self.dual_screen_btn.setObjectName("secondary")
        self.dual_screen_btn.setToolTip("Buka device yang dipilih di jendela baru terpisah (jalankan 2 layar sekaligus)")
        self.dual_screen_btn.setEnabled(False)
        self.dual_screen_btn.clicked.connect(self._on_dual_screen_clicked)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)

        connect_text = "✔ Beralih Device" if self.current_serial else "Connect device"
        self.connect_btn = QPushButton(connect_text)
        self.connect_btn.setObjectName("primary")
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

    def refresh_devices(self, force: bool = False, auto_recover: bool = True):
        """Scans for ADB devices and updates the list with auto USB recovery."""
        try:
            new_devices = self.adb.list_devices(auto_recover=auto_recover)
        except Exception:
            new_devices = []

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
        self.usb_count_label.setText(f"{len(self._devices)} detected")
        self.usb_tab_btn.setText(f"▣   USB cable  ·  {len(self._devices)}\n      Detect connected devices")

        ready_devices = [d for d in self._devices if d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == 'device']
        self.all_ready_devices = ready_devices
        if len(ready_devices) >= 2:
            self.dual_all_btn.setVisible(True)
            self.dual_all_btn.setText(f"❐ Buka {len(ready_devices)} Layar Sekaligus")
        else:
            self.dual_all_btn.setVisible(False)

        if not self._devices:
            item = QListWidgetItem("No USB devices found\n\nConnect your phone with USB debugging enabled, then refresh the device list.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_widget.addItem(item)
            return

        for dev in self._devices:
            is_wifi = ":" in dev.serial
            icon = "📶 " if is_wifi else "🔌 "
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
                self.settings_manager.current.last_wifi_ip = dev.serial
                self.settings_manager.save()
                if not self.ip_input.hasFocus():
                    self.ip_input.setText(dev.serial)
                self.switch_wifi_btn.setText("📶 Connected via Wi-Fi (LAN)")
                self.switch_wifi_btn.setToolTip("Selected device is already connected wirelessly via LAN")
                self.switch_wifi_btn.setEnabled(False)
            else:
                self.switch_wifi_btn.setText("📶 Switch USB to Wireless")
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
        self.scan_lan_btn.setText("🔍 Scan Local Network (LAN)")
        if success and found:
            self.settings_manager.current.last_wifi_ip = found[0]
            self.settings_manager.save()
            self.ip_input.setText(found[0])
            self.refresh_devices(force=True)
            QMessageBox.information(
                self, "LAN Devices Found",
                f"Discovered and connected {len(found)} device(s) on your Wi-Fi:\n{', '.join(found)}\n\n"
                "Select the device from the list above and click 'Start Mirroring'."
            )
        elif success:
            QMessageBox.information(
                self, "LAN Scan",
                "No devices found on the local subnet.\n\n"
                "Tips:\n"
                "1. Connect the phone via USB once and click '📶 Switch USB to Wireless'.\n"
                "2. Or enable 'Wireless debugging' in Developer options on your phone."
            )
        else:
            QMessageBox.warning(self, "LAN Scan Error", f"Scan error: {error}")

    def _on_item_double_clicked(self, item):
        dev = item.data(Qt.ItemDataRole.UserRole)
        if dev and (dev.state == DeviceState.DEVICE or getattr(dev.state, 'value', '') == "device"):
            self.selected_device = dev
            self.accept()

    def _on_connect_clicked(self):
        if self.selected_device:
            self.accept()

    def _on_dual_screen_clicked(self):
        if not self.selected_device:
            for d in getattr(self, 'all_ready_devices', []):
                if not self.current_serial or d.serial != self.current_serial:
                    self.selected_device = d
                    break
        if self.selected_device:
            self.is_dual_screen_requested = True
            self.accept()

    def _on_dual_all_clicked(self):
        ready = getattr(self, 'all_ready_devices', [])
        if not ready:
            ready = [d for d in self._devices if d.state == DeviceState.DEVICE or getattr(d.state, 'value', '') == 'device']
            self.all_ready_devices = ready
        if ready:
            self.is_open_all_requested = True
            self.accept()

    def _on_demo_clicked(self):
        self.is_demo_requested = True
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
        """Opens the Remote PC Transmission & Cloud Access dialog."""
        from client.ui.remote_dialog import RemotePcDialog
        dlg = RemotePcDialog(parent=self)
        dlg.exec()

