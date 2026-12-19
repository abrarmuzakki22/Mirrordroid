# client/ui/settings_dialog.py
# Polished modern dark-themed Settings Dialog for configuring MirrorDroid parameters.

import logging
from typing import Optional

from client.settings import AppSettings, SettingsManager

try:
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDialog,
        QFormLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSlider,
        QSpinBox,
        QVBoxLayout,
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

logger = logging.getLogger("mirrordroid.ui.settings")

SETTINGS_STYLE = """
QDialog {
    background-color: #0d1117;
    color: #c9d1d9;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}

QGroupBox {
    border: 1px solid #30363d;
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px;
    font-weight: 600;
    color: #58a6ff;
    font-size: 13px;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 8px;
    background-color: #0d1117;
}

QLabel {
    color: #c9d1d9;
    font-size: 12px;
}

QComboBox, QSpinBox {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 6px 10px;
    color: #f0f6fc;
    font-size: 12px;
    min-width: 130px;
}

QComboBox:hover, QSpinBox:hover {
    border-color: #8b949e;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QCheckBox {
    color: #c9d1d9;
    font-size: 12px;
    spacing: 8px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #30363d;
    border-radius: 4px;
    background-color: #161b22;
}

QCheckBox::indicator:checked {
    background-color: #238636;
    border-color: #2ea043;
}

QPushButton {
    background-color: #21262d;
    border: 1px solid #30363d;
    border-radius: 6px;
    color: #c9d1d9;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #30363d;
    border-color: #8b949e;
    color: #ffffff;
}

QPushButton#save_btn {
    background-color: #238636;
    border-color: #2ea043;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#save_btn:hover {
    background-color: #2ea043;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #21262d;
    border-radius: 3px;
}

QSlider::sub-page:horizontal {
    background: #1f6feb;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #58a6ff;
    width: 14px;
    height: 14px;
    margin-top: -4px;
    margin-bottom: -4px;
    border-radius: 7px;
}

QSlider::handle:horizontal:hover {
    background: #79c0ff;
}

QPushButton#reset_btn {
    background-color: transparent;
    border: 1px solid #da3633;
    color: #f85149;
}

QPushButton#reset_btn:hover {
    background-color: #b62324;
    color: #ffffff;
}
"""


class SettingsDialog(QDialog if PYSIDE_AVAILABLE else object):
    """Configuration dialog for video, audio, and device parameters."""

    settings_saved = Signal(AppSettings)

    def __init__(self, manager: Optional[SettingsManager] = None, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for SettingsDialog")
        super().__init__(parent)

        self.manager = manager or SettingsManager()
        self.settings = self.manager.load()

        self.setWindowTitle("MirrorDroid Settings")
        self.setStyleSheet(SETTINGS_STYLE)
        self.setFixedWidth(460)

        self._init_ui()
        self._load_values()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)
        main_layout.setContentsMargins(18, 18, 18, 18)

        # Title
        title_label = QLabel("⚙ MirrorDroid Preferences")
        title_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #f0f6fc; margin-bottom: 4px;")
        main_layout.addWidget(title_label)

        # 1. Video Group
        video_group = QGroupBox("Video Stream")
        video_layout = QFormLayout(video_group)
        video_layout.setSpacing(10)

        # Bitrate
        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItem("4 Mbps (Fast / Low Bandwidth)", 4_000_000)
        self.bitrate_combo.addItem("8 Mbps (Standard / Recommended)", 8_000_000)
        self.bitrate_combo.addItem("12 Mbps (High Quality)", 12_000_000)
        self.bitrate_combo.addItem("16 Mbps (Ultra High Quality)", 16_000_000)
        self.bitrate_combo.addItem("24 Mbps (Maximum Fidelity)", 24_000_000)
        video_layout.addRow("Video Bitrate:", self.bitrate_combo)

        # Max FPS
        self.fps_combo = QComboBox()
        self.fps_combo.addItem("30 FPS (Power Saving)", 30)
        self.fps_combo.addItem("60 FPS (Smooth / Default)", 60)
        self.fps_combo.addItem("90 FPS (High Refresh)", 90)
        self.fps_combo.addItem("120 FPS (Ultra Smooth)", 120)
        video_layout.addRow("Max FPS:", self.fps_combo)

        # Max Size
        self.size_combo = QComboBox()
        self.size_combo.addItem("Native (Original Device Resolution)", 0)
        self.size_combo.addItem("1080p (Max 1920px)", 1920)
        self.size_combo.addItem("720p (Max 1280px)", 1280)
        self.size_combo.addItem("480p (Max 800px)", 800)
        video_layout.addRow("Max Resolution:", self.size_combo)

        main_layout.addWidget(video_group)

        # 2. Audio Group
        audio_group = QGroupBox("Audio Mirroring & Sound Settings")
        audio_layout = QFormLayout(audio_group)
        audio_layout.setSpacing(10)

        self.audio_enable_cb = QCheckBox("Enable Audio Capture & Playback")
        audio_layout.addRow("", self.audio_enable_cb)

        self.audio_source_combo = QComboBox()
        self.audio_source_combo.addItem("Internal Audio Saja (Video, Musik, Game - Tanpa Mic)", 0)
        audio_layout.addRow("Audio Source:", self.audio_source_combo)

        self.audio_dup_cb = QCheckBox("Duplikasi ke Speaker HP (Bila mati: HP Mute, Suara Hanya di Laptop)")
        self.audio_dup_cb.setToolTip("Bila tidak dicentang (direkomendasikan), suara internal diputar di laptop dan speaker HP dibisukan (HP Mute). Duplikasi speaker HP hanya didukung di Android 13+.")
        audio_layout.addRow("", self.audio_dup_cb)

        self.audio_codec_combo = QComboBox()
        self.audio_codec_combo.addItem("Opus (Compressed / Low Latency)", 1)
        self.audio_codec_combo.addItem("Raw PCM (Uncompressed)", 2)
        audio_layout.addRow("Audio Codec:", self.audio_codec_combo)

        self.audio_bitrate_combo = QComboBox()
        self.audio_bitrate_combo.addItem("64 kbps (Voice / Low Bandwidth)", 64_000)
        self.audio_bitrate_combo.addItem("96 kbps (Medium)", 96_000)
        self.audio_bitrate_combo.addItem("128 kbps (Standard High Quality)", 128_000)
        self.audio_bitrate_combo.addItem("192 kbps (Maximum Fidelity)", 192_000)
        audio_layout.addRow("Audio Bitrate:", self.audio_bitrate_combo)

        vol_box = QHBoxLayout()
        vol_box.setSpacing(8)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_label = QLabel("100%")
        self.volume_label.setFixedWidth(40)
        self.volume_slider.valueChanged.connect(
            lambda v: self.volume_label.setText(f"{v}%")
        )
        vol_box.addWidget(self.volume_slider)
        vol_box.addWidget(self.volume_label)
        audio_layout.addRow("PC Volume:", vol_box)

        self.audio_mute_cb = QCheckBox("Mute Audio on PC")
        audio_layout.addRow("", self.audio_mute_cb)

        main_layout.addWidget(audio_group)

        # 3. Device Behavior Group
        device_group = QGroupBox("Device Behavior")
        device_layout = QVBoxLayout(device_group)
        device_layout.setSpacing(8)

        self.stay_awake_cb = QCheckBox("Keep Device Awake While Connected (Stay Awake)")
        self.turn_off_cb = QCheckBox("Turn Phone Screen Off While Mirroring (Power Saver)")
        device_layout.addWidget(self.stay_awake_cb)
        device_layout.addWidget(self.turn_off_cb)

        main_layout.addWidget(device_group)

        # 4. Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.reset_btn = QPushButton("Reset Defaults")
        self.reset_btn.setObjectName("reset_btn")
        self.reset_btn.clicked.connect(self._on_reset)
        btn_layout.addWidget(self.reset_btn)

        btn_layout.addStretch()

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.cancel_btn)

        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("save_btn")
        self.save_btn.clicked.connect(self._on_save)
        btn_layout.addWidget(self.save_btn)

        main_layout.addLayout(btn_layout)

    def _load_values(self):
        s = self.settings

        # Bitrate
        idx = self.bitrate_combo.findData(s.bit_rate)
        if idx >= 0:
            self.bitrate_combo.setCurrentIndex(idx)

        # FPS
        idx = self.fps_combo.findData(s.max_fps)
        if idx >= 0:
            self.fps_combo.setCurrentIndex(idx)

        # Size
        idx = self.size_combo.findData(s.max_size)
        if idx >= 0:
            self.size_combo.setCurrentIndex(idx)

        # Audio
        self.audio_enable_cb.setChecked(s.audio_enabled)
        idx = self.audio_source_combo.findData(s.audio_source)
        if idx >= 0:
            self.audio_source_combo.setCurrentIndex(idx)
        self.audio_dup_cb.setChecked(s.audio_dup)
        idx = self.audio_codec_combo.findData(s.audio_codec)
        if idx >= 0:
            self.audio_codec_combo.setCurrentIndex(idx)
        idx = self.audio_bitrate_combo.findData(s.audio_bit_rate)
        if idx >= 0:
            self.audio_bitrate_combo.setCurrentIndex(idx)
        vol_pct = int(max(0.0, min(1.0, s.audio_volume)) * 100)
        self.volume_slider.setValue(vol_pct)
        self.volume_label.setText(f"{vol_pct}%")
        self.audio_mute_cb.setChecked(s.audio_muted)

        # Device
        self.stay_awake_cb.setChecked(s.stay_awake)
        self.turn_off_cb.setChecked(s.turn_screen_off)

    def _on_save(self):
        br = self.bitrate_combo.currentData()
        if br is not None:
            self.settings.bit_rate = int(br)
        fps = self.fps_combo.currentData()
        if fps is not None:
            self.settings.max_fps = int(fps)
        sz = self.size_combo.currentData()
        if sz is not None:
            self.settings.max_size = int(sz)

        self.settings.audio_enabled = self.audio_enable_cb.isChecked()
        audio_src = self.audio_source_combo.currentData()
        self.settings.audio_source = 0 if audio_src is None else int(audio_src)
        self.settings.audio_dup = self.audio_dup_cb.isChecked()
        codec = self.audio_codec_combo.currentData()
        if codec is not None:
            self.settings.audio_codec = int(codec)
        abr = self.audio_bitrate_combo.currentData()
        if abr is not None:
            self.settings.audio_bit_rate = int(abr)
        self.settings.audio_volume = float(self.volume_slider.value()) / 100.0
        self.settings.audio_muted = self.audio_mute_cb.isChecked()

        self.settings.stay_awake = self.stay_awake_cb.isChecked()
        self.settings.turn_screen_off = self.turn_off_cb.isChecked()

        self.manager.save(self.settings)
        self.settings_saved.emit(self.settings)
        self.accept()

    def _on_reset(self):
        self.manager.reset_to_defaults()
        self.settings = self.manager.current
        self._load_values()
