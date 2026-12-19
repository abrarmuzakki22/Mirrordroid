# client/ui/help_dialog.py
# Polished modern dark-themed Help & Shortcuts Modal for MirrorDroid.

from typing import Optional

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QDialog,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
    )
    PYSIDE_AVAILABLE = True
except ImportError:
    PYSIDE_AVAILABLE = False

HELP_STYLE = """
QDialog {
    background-color: #0d1117;
    color: #c9d1d9;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}

QLabel#title {
    color: #f0f6fc;
    font-size: 16px;
    font-weight: 700;
}

QLabel#subtitle {
    color: #8b949e;
    font-size: 12px;
}

QTableWidget {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 8px;
    gridline-color: #21262d;
    color: #c9d1d9;
    font-size: 12px;
}

QTableWidget::item {
    padding: 6px 10px;
    border-bottom: 1px solid #21262d;
}

QHeaderView::section {
    background-color: #21262d;
    color: #58a6ff;
    padding: 6px 10px;
    border: none;
    font-weight: 600;
    font-size: 12px;
}

QPushButton#close_btn {
    background-color: #238636;
    border: 1px solid #2ea043;
    border-radius: 6px;
    color: #ffffff;
    padding: 6px 18px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#close_btn:hover {
    background-color: #2ea043;
}
"""

SHORTCUTS_DATA = [
    ("Instalasi & Shortcut", "Desktop / Folder", "MirrorDroid.exe & shortcut Desktop 'MirrorDroid' otomatis dibuat saat peluncuran pertama Launch_MirrorDroid.bat (atau ekstrak ZIP portabel)."),
    ("Koneksi HP (USB)", "Kabel Data", "Aktifkan USB Debugging di Opsi Developer HP → colok kabel USB → tekan 'Allow USB debugging' di layar HP."),
    ("Koneksi HP (Wi-Fi)", "Tanpa Kabel", "Colok USB 1x → klik 'Aktifkan dari USB Tercolok', atau aktifkan Wireless Debugging di HP pada Wi-Fi yang sama."),
    ("Remote PC", "Screen Laptop", "Klik tab '◈ Screen Laptop (Remote PC)' di atas untuk mengakses layar laptop ini dari HP Android."),
    ("Panduan Lengkap", "CARA_PAKAI.txt / ?", "Panduan ini selalu bisa dibuka kapan saja lewat tombol '? Panduan' di pojok kanan atas atau menekan F1 saat mirroring."),
    ("Pembaruan (Update)", "Tombol ⟳ Update", "Klik tombol '⟳ Update' di pojok kanan atas untuk memeriksa & menginstal versi MirrorDroid terbaru dari GitHub Releases."),
    ("Tampilan", "F11", "Toggle Layar Penuh (Fullscreen)"),
    ("Overlay Menu", "F12", "Toggle Sembunyikan / Tampilkan Menu Atas"),
    ("Overlay Status", "F9", "Toggle Sembunyikan / Tampilkan Status Bar Bawah"),
    ("Diagnostik", "F8", "Toggle Overlay HUD Statistik & FPS"),
    ("Bantuan", "F1", "Buka Dialog Pintasan & Bantuan ini"),
    ("Navigasi", "Esc / Klik Kanan", "Kembali (Back) / Keluar Fullscreen"),
    ("Navigasi", "Klik Tengah", "Android Home"),
    ("Mouse Gestur", "Klik Kiri & Geser", "Sentuh & Geser (Touch Tap & Swipe / Drag)"),
    ("Mouse Gestur", "Scroll Roda Mouse", "Gulir Vertikal Layar"),
    ("Kontrol Android", "Bebas Konflik", "Tombol Ctrl & Shift dibebaskan sepenuhnya agar dapat digunakan mengetik di ponsel tanpa konflik"),
]


class HelpDialog(QDialog if PYSIDE_AVAILABLE else object):
    """Modal displaying keyboard shortcuts and mouse interaction cheat sheet."""

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for HelpDialog")
        super().__init__(parent)

        self.setWindowTitle("MirrorDroid — Keyboard & Mouse Shortcuts")
        self.setStyleSheet(HELP_STYLE)
        self.resize(540, 500)

        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header
        title = QLabel("⌨️ Keyboard & Mouse Controls", self)
        title.setObjectName("title")
        subtitle = QLabel("Control your Android device naturally using standard desktop shortcuts.", self)
        subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Table
        table = QTableWidget(len(SHORTCUTS_DATA), 3, self)
        table.setHorizontalHeaderLabels(["Category", "Shortcut / Action", "Function"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        for row, (cat, key, desc) in enumerate(SHORTCUTS_DATA):
            item_cat = QTableWidgetItem(cat)
            item_key = QTableWidgetItem(key)
            item_desc = QTableWidgetItem(desc)

            # Style key column bold
            item_key.setForeground(Qt.GlobalColor.white)
            table.setItem(row, 0, item_cat)
            table.setItem(row, 1, item_key)
            table.setItem(row, 2, item_desc)

        layout.addWidget(table)

        # Close button
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Got it", self)
        close_btn.setObjectName("close_btn")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)
