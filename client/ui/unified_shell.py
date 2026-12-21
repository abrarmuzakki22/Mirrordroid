# client/ui/unified_shell.py
# Single-window Unified Workspace hosting both Phone Mirror (Screen HP) and Remote PC
# (Screen Laptop) with Windows System Tray persistence and single-instance IPC.

import logging
import os
import sys
import threading
import time
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QTimer, QIODevice, Signal
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from client.adb import AdbManager, DeviceState
from client.ui.device_picker import DevicePicker
from client.ui.remote_dialog import RemotePcDialog

logger = logging.getLogger("MirrorDroid.Workspace")

SINGLE_INSTANCE_KEY = "MirrorDroid_Unified_Workspace_IPC_v1"


def _resolve_icon_file() -> str:
    for candidate in [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets", "icon.png"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "_internal", "assets", "icon.png"),
    ]:
        if candidate and os.path.exists(candidate):
            return candidate
    return ""


WORKSPACE_STYLE = """
QMainWindow#unifiedWorkspace {
    background-color: #070B12;
    color: #F0F6FC;
    font-family: 'Plus Jakarta Sans', 'Segoe UI', 'Inter', -apple-system, sans-serif;
}
QFrame#workspaceTopBar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #070B12, stop:0.5 #0D1526, stop:1 #070B12);
    border-bottom: 1px solid rgba(56, 189, 248, 0.14);
}
QLabel#wsBrandLabel {
    color: #F0F6FC;
    font-size: 15px;
    font-weight: 800;
    letter-spacing: -0.2px;
}
QFrame#modeCapsuleTrack {
    background-color: #0B111E;
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 15px;
}
QPushButton.modeSwitchBtn {
    background-color: transparent;
    color: #94A3B8;
    border: none;
    border-radius: 11px;
    padding: 6px 18px;
    font-size: 12.5px;
    font-weight: 700;
}
QPushButton.modeSwitchBtn:hover {
    background-color: rgba(255, 255, 255, 0.05);
    color: #F0F6FC;
}
QPushButton.modeSwitchBtn:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #00B4D8);
    color: #FFFFFF;
}
QPushButton#wsStatusPill {
    background-color: rgba(15, 23, 42, 0.85);
    color: #94A3B8;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 14px;
    padding: 5px 14px;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton#wsTrayBtn {
    background-color: rgba(22, 32, 54, 0.72);
    color: #CBD5E1;
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 12px;
    padding: 6px 13px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#wsTrayBtn:hover {
    background-color: #1E293B;
    color: #FFFFFF;
    border-color: rgba(0, 210, 255, 0.35);
}
QMessageBox {
    background-color: #0E1525;
    color: #F0F6FC;
}
QMessageBox QLabel {
    color: #F0F6FC;
    font-size: 13px;
}
"""


def try_notify_running_instance(command: str = "SHOW_PHONE", timeout_ms: int = 800) -> bool:
    """Sends a command to an already-running MirrorDroid workspace instance.
    Returns True only if the running instance actively acknowledges with 'OK'.
    If the pipe is stale, abandoned, or hung, returns False so the caller can launch cleanly.
    """
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    if not socket.waitForConnected(timeout_ms):
        return False
    try:
        socket.write(command.encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(timeout_ms)
        if not socket.waitForReadyRead(timeout_ms):
            logger.warning("Running instance connected but did not respond in time; treating as unresponsive.")
            return False
        reply = bytes(socket.readAll()).decode("utf-8", errors="ignore").strip()
        if reply == "OK":
            return True
        return False
    except Exception as e:
        logger.debug(f"IPC notification note: {e}")
        return False
    finally:
        socket.disconnectFromServer()


def _resolve_app_icon() -> QIcon:
    for candidate in [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets", "icon.png"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "_internal", "assets", "icon.png"),
    ]:
        if candidate and os.path.exists(candidate):
            return QIcon(candidate)
    return QIcon()


class UnifiedWorkspaceWindow(QMainWindow):
    """
    Single integrated window containing:
      - Top Main Menu mode switcher ('Screen HP' vs 'Screen Laptop')
      - Page 0: Embedded Phone Device Picker or Live Phone Mirror View
      - Page 1: Embedded Remote PC / Google OAuth / Presence Manager
      - System Tray service keeping Remote PC accessible even when window is closed
    """

    _update_progress_signal = Signal(object, object, str)

    def __init__(
        self,
        adb_manager: Optional[AdbManager] = None,
        connect_phone_fn: Optional[Callable[..., Any]] = None,
        connect_demo_fn: Optional[Callable[[Callable[[], None]], Any]] = None,
        connect_apk_fn: Optional[Callable[..., Any]] = None,
        initial_tab: int = 0,
        background_mode: bool = False,
        auto_connect_single_phone: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("unifiedWorkspace")
        self.setWindowTitle("MirrorDroid · Screen HP & Remote Laptop")
        self.setMinimumSize(780, 580)
        self.resize(1120, 740)
        self.setStyleSheet(WORKSPACE_STYLE)

        icon = _resolve_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        self.adb = adb_manager or AdbManager()
        self._connect_phone_fn = connect_phone_fn
        self._connect_demo_fn = connect_demo_fn
        self._connect_apk_fn = connect_apk_fn
        self._background_mode = background_mode
        self._force_quit = False
        self._tray_hint_shown = False

        self._phone_widget: Optional[QWidget] = None
        self._device_picker: Optional[DevicePicker] = None
        self._ipc_server: Optional[QLocalServer] = None
        self._tray_icon: Optional[QSystemTrayIcon] = None
        self._update_progress_dlg: Optional[QDialog] = None
        self._update_cancel_event: Optional[threading.Event] = None
        self._update_dl_start: float = 0.0
        self._update_progress_signal.connect(self._on_update_progress, Qt.ConnectionType.QueuedConnection)

        self._build_ui()
        self._setup_single_instance_server()
        self._setup_tray(icon)

        # Initialize embedded Remote PC module with auto-start enabled
        self.remote_panel = RemotePcDialog(
            parent=self,
            embedded=True,
            auto_start=True,
            background_mode=background_mode,
        )
        self.remote_panel.presence_status_changed.connect(self._on_remote_presence_changed)
        self.stack.addWidget(self.remote_panel)  # Index 1

        # Build Page 0 (Phone Mode: starts with DevicePicker inline until phone connects)
        self._show_device_picker_inline()
        self.switch_mode(initial_tab)

        if auto_connect_single_phone and not background_mode and initial_tab == 0:
            QTimer.singleShot(250, self, self._try_auto_connect_single_phone)

    def _build_ui(self):
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top Mode Bar (shown on DevicePicker & Remote PC; hidden during live Screen HP since controls sit in HUD header)
        top_bar = QFrame(central)
        top_bar.setObjectName("workspaceTopBar")
        top_bar.setFixedHeight(56)
        self.top_bar = top_bar
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(18, 8, 18, 8)
        tb.setSpacing(12)

        self.brand_emblem = QLabel(top_bar)
        self.brand_emblem.setFixedSize(28, 28)
        icon_file = _resolve_icon_file()
        if icon_file:
            self.brand_emblem.setPixmap(
                QPixmap(icon_file).scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        tb.addWidget(self.brand_emblem)

        brand = QLabel('Mirror<span style="color:#00D2FF;">Droid</span>')
        brand.setObjectName("wsBrandLabel")
        tb.addWidget(brand)

        tb.addSpacing(8)

        capsule = QFrame(top_bar)
        capsule.setObjectName("modeCapsuleTrack")
        cap_layout = QHBoxLayout(capsule)
        cap_layout.setContentsMargins(4, 4, 4, 4)
        cap_layout.setSpacing(4)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.btn_mode_phone = QPushButton("● Screen HP")
        self.btn_mode_phone.setProperty("class", "modeSwitchBtn")
        self.btn_mode_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_phone.setCheckable(True)
        self.btn_mode_phone.setToolTip("Tampilkan dan kendalikan layar smartphone Android di komputer ini")
        self.btn_mode_phone.clicked.connect(lambda: self.switch_mode(0))

        self.btn_mode_laptop = QPushButton("◈ Screen Laptop (Remote PC)")
        self.btn_mode_laptop.setProperty("class", "modeSwitchBtn")
        self.btn_mode_laptop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_laptop.setCheckable(True)
        self.btn_mode_laptop.setToolTip("Akses layar laptop ini dari HP Android (otomatis online)")
        self.btn_mode_laptop.clicked.connect(lambda: self.switch_mode(1))

        self.mode_group.addButton(self.btn_mode_phone, 0)
        self.mode_group.addButton(self.btn_mode_laptop, 1)
        cap_layout.addWidget(self.btn_mode_phone)
        cap_layout.addWidget(self.btn_mode_laptop)
        tb.addWidget(capsule)

        tb.addStretch(1)

        self.btn_remote_status_pill = QPushButton("○ Remote: Memulai...")
        self.btn_remote_status_pill.setObjectName("wsStatusPill")
        self.btn_remote_status_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remote_status_pill.setToolTip("Klik untuk membuka pengaturan Screen Laptop / Remote PC")
        self.btn_remote_status_pill.clicked.connect(lambda: self.switch_mode(1))
        tb.addWidget(self.btn_remote_status_pill)

        self.btn_hide_to_tray = QPushButton("▾ Tray Background")
        self.btn_hide_to_tray.setObjectName("wsTrayBtn")
        self.btn_hide_to_tray.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hide_to_tray.setToolTip("Sembunyikan ke System Tray (Remote PC tetap aktif untuk HP)")
        self.btn_hide_to_tray.clicked.connect(self.hide_to_tray)
        tb.addWidget(self.btn_hide_to_tray)

        self.btn_help_guide = QPushButton("? Panduan")
        self.btn_help_guide.setObjectName("wsTrayBtn")
        self.btn_help_guide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_help_guide.setToolTip("Buka panduan instalasi, koneksi HP, dan pintasan keyboard (selalu tersedia kapan saja)")
        self.btn_help_guide.clicked.connect(self._open_help_dialog)
        tb.addWidget(self.btn_help_guide)

        self.btn_check_update = QPushButton("⟳ Update")
        self.btn_check_update.setObjectName("wsTrayBtn")
        self.btn_check_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_update.setToolTip("Periksa dan unduh pembaruan MirrorDroid terbaru dari GitHub")
        self.btn_check_update.clicked.connect(self._on_check_update_clicked)
        tb.addWidget(self.btn_check_update)

        root.addWidget(top_bar)

        self.stack = QStackedWidget(central)
        self.phone_page = QWidget(self.stack)
        self.phone_layout = QVBoxLayout(self.phone_page)
        self.phone_layout.setContentsMargins(0, 0, 0, 0)
        self.phone_layout.setSpacing(0)
        self.stack.addWidget(self.phone_page)  # Index 0

        root.addWidget(self.stack, 1)

    def _update_top_bar_visibility(self):
        if hasattr(self, "top_bar") and self.top_bar is not None:
            is_fs = bool(self.isFullScreen() or (self.windowState() & Qt.WindowState.WindowFullScreen))
            hide_redundant = (
                self.stack.currentIndex() == 0 and (self._phone_widget is not None or is_fs)
            )
            self.top_bar.setVisible(not hide_redundant)

    def switch_mode(self, index: int):
        """Switches cleanly between Screen HP (0) and Screen Laptop (1) inside one window."""
        clamped = 1 if index == 1 else 0
        if clamped == self.stack.currentIndex():
            self.btn_mode_phone.setChecked(clamped == 0)
            self.btn_mode_laptop.setChecked(clamped == 1)
            self._update_top_bar_visibility()
            return
        self.stack.setUpdatesEnabled(False)
        try:
            if clamped == 1 and (self.isFullScreen() or (self.windowState() & Qt.WindowState.WindowFullScreen)):
                if self._phone_widget is not None and hasattr(self._phone_widget, "_toggle_fullscreen"):
                    self._phone_widget._toggle_fullscreen()
                else:
                    self.showNormal()
            self.stack.setCurrentIndex(clamped)
            self.btn_mode_phone.setChecked(clamped == 0)
            self.btn_mode_laptop.setChecked(clamped == 1)
            self._update_top_bar_visibility()
        finally:
            self.stack.setUpdatesEnabled(True)

    def _open_help_dialog(self):
        from client.ui.help_dialog import HelpDialog
        dlg = HelpDialog(self)
        dlg.exec()

    def _on_check_update_clicked(self):
        from PySide6.QtWidgets import QMessageBox
        from client.updater import check_for_updates, APP_VERSION

        self.btn_check_update.setEnabled(False)
        self.btn_check_update.setText("⟳ Mengecek...")

        def _worker():
            try:
                info = check_for_updates(timeout=8.0)
                QTimer.singleShot(0, self, lambda res=info: self._on_update_check_done(res, ""))
            except Exception as exc:
                err_msg = str(exc)
                QTimer.singleShot(0, self, lambda err=err_msg: self._on_update_check_done(None, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_check_done(self, info, error: str):
        from PySide6.QtWidgets import QMessageBox
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        from client.updater import (
            APP_VERSION,
            RELEASES_PAGE_URL,
            choose_best_update_url,
            download_and_apply_windows_update,
        )

        self.btn_check_update.setEnabled(True)
        self.btn_check_update.setText("⟳ Update")

        if error or info is None:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle("Cek Pembaruan MirrorDroid")
            box.setText(
                f"Versi terpasang saat ini: v{APP_VERSION}\n\n"
                f"Tidak dapat memeriksa rilis otomatis ({error or 'tidak ada rilis'}).\n"
                "Anda dapat memeriksa pembaruan langsung di halaman GitHub Releases."
            )
            open_btn = box.addButton("Buka GitHub Releases", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Tutup", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == open_btn:
                QDesktopServices.openUrl(QUrl(RELEASES_PAGE_URL))
            return

        if not info.has_update:
            QMessageBox.information(
                self,
                "MirrorDroid Sudah Terbaru",
                f"Anda sudah menggunakan versi terbaru (v{info.current_version}).",
            )
            return

        target_url, is_patch = choose_best_update_url(info)
        mode_note = (
            "\n\nMode update cepat (patch kecil, otomatis lanjut jika terputus)."
            if is_patch
            else "\n\nFile unduhan akan disimpan di cache & otomatis lanjut jika terputus."
        )
        msg = (
            f"Tersedia versi baru: v{info.latest_version} (terpasang: v{info.current_version}).\n\n"
            f"{info.release_notes or 'Pembaruan perbaikan bug dan peningkatan performa.'}"
            f"{mode_note}"
        )
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Pembaruan Tersedia")
        box.setText(msg)
        can_auto = bool(getattr(sys, "frozen", False) and os.name == "nt" and target_url)
        install_btn = box.addButton(
            "Update Cepat (Patch)" if (can_auto and is_patch) else ("Download & Update Otomatis" if can_auto else "Buka Halaman Download"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton("Nanti", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() != install_btn:
            return

        if not can_auto:
            QDesktopServices.openUrl(QUrl(info.release_url))
            return

        self.btn_check_update.setEnabled(False)
        self.btn_check_update.setText("⟳ Mengunduh...")
        self._show_update_progress_dialog(info.latest_version)

        cancel_ev = threading.Event()
        self._update_cancel_event = cancel_ev
        self._update_dl_start = time.monotonic()

        def _on_prog(downloaded: int, total: int, status: str):
            self._update_progress_signal.emit(downloaded, total, status)

        def _dl():
            try:
                ok = download_and_apply_windows_update(
                    target_url,
                    progress_cb=_on_prog,
                    cancel_event=cancel_ev,
                    version=info.latest_version,
                )
                QTimer.singleShot(0, self, lambda success=ok, cancelled=cancel_ev.is_set(): self._on_update_downloaded(success, "", cancelled))
            except Exception as exc:
                err_msg = str(exc)
                QTimer.singleShot(0, self, lambda err=err_msg, cancelled=cancel_ev.is_set(): self._on_update_downloaded(False, err, cancelled))

        threading.Thread(target=_dl, daemon=True).start()

    def _show_update_progress_dialog(self, version_str: str):
        if self._update_progress_dlg is not None:
            try:
                self._update_progress_dlg.close()
            except Exception:
                pass

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Mengunduh Pembaruan v{version_str}")
        dlg.setModal(True)
        dlg.setFixedWidth(440)
        dlg.setStyleSheet(
            "QDialog { background:#0B1220; color:#F0F6FC; border:1px solid rgba(56,189,248,0.28); }"
            "QLabel { color:#E2E8F0; font-size:12.5px; }"
            "QProgressBar { background:#111B2E; border:1px solid rgba(148,163,184,0.25); border-radius:8px; height:18px; text-align:center; color:#FFFFFF; font-weight:700; font-size:11px; }"
            "QProgressBar::chunk { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0284C7, stop:1 #00D2FF); border-radius:7px; }"
            "QPushButton { background:#1E293B; color:#F0F6FC; border:1px solid rgba(148,163,184,0.25); border-radius:8px; padding:7px 16px; font-weight:600; }"
            "QPushButton:hover { background:#334155; }"
        )
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        lbl_status = QLabel("Menghubungkan ke server GitHub...")
        lbl_status.setStyleSheet("font-size:13.5px; font-weight:700; color:#38BDF8;")
        layout.addWidget(lbl_status)

        bar = QProgressBar(dlg)
        bar.setRange(0, 0)
        layout.addWidget(bar)

        lbl_detail = QLabel("Menyiapkan unduhan...")
        lbl_detail.setStyleSheet("color:#94A3B8; font-size:12px;")
        layout.addWidget(lbl_detail)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("Batal")
        btn_cancel.clicked.connect(self._cancel_update_download)
        btn_row.addWidget(btn_cancel)
        layout.addLayout(btn_row)

        dlg._lbl_status = lbl_status
        dlg._bar = bar
        dlg._lbl_detail = lbl_detail
        dlg._btn_cancel = btn_cancel
        dlg.rejected.connect(self._cancel_update_download)
        self._update_progress_dlg = dlg
        dlg.show()

    def _cancel_update_download(self):
        if self._update_cancel_event is not None:
            self._update_cancel_event.set()
        if self._update_progress_dlg is not None:
            self._update_progress_dlg._lbl_status.setText("Membatalkan unduhan...")
            self._update_progress_dlg._btn_cancel.setEnabled(False)

    def _on_update_progress(self, downloaded: int, total: int, status: str):
        dlg = self._update_progress_dlg
        if dlg is None:
            return
        dlg._lbl_status.setText(status)
        self.btn_check_update.setText(f"⟳ {int(downloaded * 100 / total)}%" if total > 0 else "⟳ Mengunduh...")
        if total > 0:
            if dlg._bar.maximum() == 0:
                dlg._bar.setRange(0, 100)
            pct = min(100, int(downloaded * 100 / total))
            dlg._bar.setValue(pct)
            dl_mb = downloaded / (1024 * 1024)
            tot_mb = total / (1024 * 1024)
            elapsed = max(0.1, time.monotonic() - self._update_dl_start)
            speed_mb = (downloaded / (1024 * 1024)) / elapsed
            dlg._lbl_detail.setText(f"{dl_mb:.1f} MB / {tot_mb:.1f} MB ({pct}%) • {speed_mb:.2f} MB/s")
        else:
            dlg._bar.setRange(0, 0)
            if downloaded > 0:
                dlg._lbl_detail.setText(f"Terunduh: {downloaded / (1024 * 1024):.1f} MB")
            else:
                dlg._lbl_detail.setText("Menunggu respons server...")

    def _on_update_downloaded(self, success: bool, error: str, cancelled: bool = False):
        from PySide6.QtWidgets import QMessageBox

        if self._update_progress_dlg is not None:
            try:
                self._update_progress_dlg.close()
                self._update_progress_dlg.deleteLater()
            except Exception:
                pass
            self._update_progress_dlg = None

        self.btn_check_update.setEnabled(True)
        self.btn_check_update.setText("⟳ Update")
        if cancelled:
            QMessageBox.information(self, "Unduhan Dibatalkan", "Proses pembaruan dibatalkan.")
            return
        if success:
            QMessageBox.information(
                self,
                "Memasang Pembaruan",
                "Pembaruan selesai diunduh. MirrorDroid akan ditutup dan dibuka ulang secara otomatis.",
            )
            self.quit_application()
        else:
            QMessageBox.warning(
                self,
                "Gagal Update Otomatis",
                f"Gagal mengunduh pembaruan: {error}\nSilakan unduh manual dari GitHub Releases.",
            )

    def _on_remote_presence_changed(self, is_online: bool, label: str):
        if is_online:
            self.btn_remote_status_pill.setText(f"{label} • Remote PC Siap")
            self.btn_remote_status_pill.setStyleSheet(
                "QPushButton#wsStatusPill { background:rgba(16, 185, 129, 0.14); color:#00F29B; border:1px solid rgba(16, 185, 129, 0.34); border-radius:14px; padding:5px 14px; font-size:11.5px; font-weight:700; }"
            )
        else:
            self.btn_remote_status_pill.setText("○ Remote PC: Offline")
            self.btn_remote_status_pill.setStyleSheet(
                "QPushButton#wsStatusPill { background:rgba(15, 23, 42, 0.85); color:#94A3B8; border:1px solid rgba(148, 163, 184, 0.18); border-radius:14px; padding:5px 14px; font-size:11.5px; font-weight:700; }"
            )
        if self._tray_icon:
            self._tray_icon.setToolTip(f"MirrorDroid · Remote PC {label}")

    def _clear_phone_page(self):
        if self._device_picker is not None:
            try:
                self._device_picker.hide()
                self._device_picker._auto_timer.stop()
                self._device_picker.setParent(None)
                self._device_picker.deleteLater()
            except Exception:
                pass
            self._device_picker = None

        if self._phone_widget is not None:
            try:
                self._phone_widget.close()
                self._phone_widget.setParent(None)
                self._phone_widget.deleteLater()
            except Exception:
                pass
            self._phone_widget = None

        while self.phone_layout.count():
            item = self.phone_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)

    def _show_device_picker_inline(self):
        self._clear_phone_page()
        picker = DevicePicker(self.adb, parent=self.phone_page, embedded=True)
        picker.connect_accepted.connect(lambda p=picker: self._on_picker_connect(p))
        picker.demo_requested.connect(self._on_picker_demo)
        picker.remote_pc_requested.connect(lambda: self.switch_mode(1))
        picker.apk_mirror_connected.connect(self._on_picker_apk_mirror, Qt.ConnectionType.QueuedConnection)
        self._device_picker = picker
        self.phone_layout.addWidget(picker, 1)
        self._update_top_bar_visibility()

    def _try_auto_connect_single_phone(self):
        """If exactly one ready ADB device is already attached at startup, attach Screen HP automatically."""
        if self._phone_widget is not None:
            return

        def _probe():
            try:
                devices = self.adb.list_devices(auto_recover=False)
                ready = [d for d in devices if d.state == DeviceState.DEVICE or getattr(d.state, "value", "") == "device"]
                if len(ready) == 1 and self._connect_phone_fn:
                    serial = ready[0].serial
                    QTimer.singleShot(0, self, lambda s=serial: self._launch_if_idle(s))
            except Exception as e:
                logger.debug(f"Single-phone auto check skipped: {e}")

        threading.Thread(target=_probe, daemon=True).start()

    def _launch_if_idle(self, serial: str):
        if self._phone_widget is None:
            self._launch_phone_session(serial, extra_serials=[])

    def _on_picker_connect(self, picker: DevicePicker):
        if picker.is_open_all_requested and getattr(picker, "all_ready_devices", None):
            serial = picker.all_ready_devices[0].serial
            extras = [d.serial for d in picker.all_ready_devices[1:]]
        elif picker.selected_device:
            serial = picker.selected_device.serial
            extras = [d.serial for d in picker.all_ready_devices if d.serial != serial][:1] if picker.is_dual_screen_requested else []
        else:
            return
        self._launch_phone_session(serial, extra_serials=extras)

    def _on_picker_apk_mirror(self, video_sock, control_sock, peer_ip: str):
        if not self._connect_apk_fn:
            return
        self._clear_phone_page()
        try:
            win = self._connect_apk_fn(video_sock, control_sock, peer_ip, lambda: self.switch_mode(1))
            if win is not None:
                self._phone_widget = win
                self.phone_layout.addWidget(win, 1)
                win.show()
                self.switch_mode(0)
                if self.isMinimized() or not self.isVisible():
                    self.showNormal()
                self.raise_()
                self.activateWindow()
            else:
                self._show_device_picker_inline()
        except Exception as e:
            logger.error(f"Failed starting APK mirror from {peer_ip}: {e}")
            self._show_device_picker_inline()

    def _on_picker_demo(self):
        if not self._connect_demo_fn:
            return
        self._clear_phone_page()
        try:
            win = self._connect_demo_fn(lambda: self.switch_mode(1))
            if win is not None:
                self._phone_widget = win
                self.phone_layout.addWidget(win, 1)
                win.show()
                self.switch_mode(0)
        except Exception as e:
            logger.error(f"Failed starting demo mode inside workspace: {e}")
            self._show_device_picker_inline()

    def _launch_phone_session(self, serial: str, extra_serials=None):
        if not self._connect_phone_fn:
            return
        self._clear_phone_page()
        try:
            win = self._connect_phone_fn(serial, extra_serials or [], lambda: self.switch_mode(1))
            if win is not None:
                self._phone_widget = win
                self.phone_layout.addWidget(win, 1)
                win.show()
                self.switch_mode(0)
            else:
                self._show_device_picker_inline()
        except Exception as e:
            logger.error(f"Failed starting phone mirror for {serial}: {e}")
            self._show_device_picker_inline()

    def start_demo_immediately(self):
        """Directly launches Demo mode into Page 0."""
        self._on_picker_demo()

    # --- Single Instance IPC Server ---
    def _setup_single_instance_server(self):
        QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        server = QLocalServer(self)
        if server.listen(SINGLE_INSTANCE_KEY):
            server.newConnection.connect(self._on_ipc_connection)
            self._ipc_server = server
        else:
            logger.debug(f"Could not bind single-instance IPC server: {server.errorString()}")

    def _on_ipc_connection(self):
        if not self._ipc_server:
            return
        while self._ipc_server.hasPendingConnections():
            sock = self._ipc_server.nextPendingConnection()
            if sock.waitForReadyRead(400):
                cmd = bytes(sock.readAll()).decode("utf-8", errors="ignore").strip()
            else:
                cmd = "SHOW_PHONE"
            sock.write(b"OK")
            sock.flush()
            sock.disconnectFromServer()
            self._handle_ipc_command(cmd)

    def _handle_ipc_command(self, cmd: str):
        if cmd == "PING":
            return
        if cmd == "SHOW_REMOTE":
            self.switch_mode(1)
        elif cmd == "SHOW_PHONE":
            self.switch_mode(0)
        self.bring_to_front()

    def bring_to_front(self):
        self.show()
        if hasattr(self, 'setWindowState'):
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized | Qt.WindowState.WindowActive)
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                current_tid = user32.GetCurrentThreadId()
                fg_hwnd = user32.GetForegroundWindow()
                fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
                if fg_tid and fg_tid != current_tid:
                    user32.AttachThreadInput(current_tid, fg_tid, True)
                    user32.SetForegroundWindow(hwnd)
                    user32.SetFocus(hwnd)
                    user32.AttachThreadInput(current_tid, fg_tid, False)
                else:
                    user32.SetForegroundWindow(hwnd)
            except Exception as e:
                logger.debug(f"bring_to_front win32 note: {e}")

    # --- System Tray ---
    def _setup_tray(self, icon: QIcon):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self)
        if icon.isNull():
            icon = self.style().standardIcon(self.style().StandardPixmap.SP_ComputerIcon)
        tray.setIcon(icon)
        tray.setToolTip("MirrorDroid · Layanan Remote PC Aktif")

        menu = QMenu(self)
        act_phone = QAction("● Buka Menu Screen HP", self)
        act_phone.triggered.connect(lambda: (self.switch_mode(0), self.bring_to_front()))
        menu.addAction(act_phone)

        act_remote = QAction("◈ Buka Menu Screen Laptop (Remote PC)", self)
        act_remote.triggered.connect(lambda: (self.switch_mode(1), self.bring_to_front()))
        menu.addAction(act_remote)

        menu.addSeparator()

        act_quit = QAction("✕ Keluar Total (Matikan Layanan)", self)
        act_quit.triggered.connect(self.quit_completely)
        menu.addAction(act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray_icon = tray

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.raise_()
                self.activateWindow()
            else:
                self.bring_to_front()

    def hide_to_tray(self):
        self._clear_phone_page()
        self._show_device_picker_inline()
        self.hide()
        if self._tray_icon and not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray_icon.showMessage(
                "MirrorDroid Aktif di System Tray",
                "Layanan Remote PC tetap online di latar belakang agar HP dapat mengakses layar komputer kapan saja.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def quit_completely(self):
        self._force_quit = True
        self._clear_phone_page()
        if hasattr(self, "remote_panel") and self.remote_panel:
            self.remote_panel.shutdown_service()
        if self._tray_icon:
            self._tray_icon.hide()
        if self._ipc_server:
            try:
                self._ipc_server.close()
            except Exception:
                pass
        QApplication.quit()

    def closeEvent(self, event):
        if not self._force_quit and self._tray_icon and self._tray_icon.isVisible():
            keep_bg = self.remote_panel.chk_online_presence.isChecked() or self.remote_panel.settings_manager.current.remote_auto_online
            if keep_bg:
                event.ignore()
                self.hide_to_tray()
                return
        self.quit_completely()
        super().closeEvent(event)

