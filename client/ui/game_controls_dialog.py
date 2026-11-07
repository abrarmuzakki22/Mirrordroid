# client/ui/game_controls_dialog.py
# MirrorDroid Game Controls & Keymapping Studio Dialog.
# Configures WASD virtual analog stick positioning, radius, opacity, and action keys.
# Designed in Obsidian Dark Cyber-Slate theme matching Stitch screen 93ff9a239f6f4399b6232fc70673fe46.

import logging
from typing import Optional, Tuple

try:
    from PySide6.QtCore import Qt, QRect, QPoint, Signal
    from PySide6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QPainterPath
    from PySide6.QtWidgets import (
        QDialog,
        QWidget,
        QVBoxLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSlider,
        QComboBox,
        QCheckBox,
        QFrame,
        QGridLayout,
        QScrollArea,
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class QDialog:
        def __init__(self, *args, **kwargs): pass
    class QWidget: pass

from client.settings import SettingsManager, AppSettings
from client.ui.video_widget import GAME_PROFILES, VideoWidget

logger = logging.getLogger("mirrordroid.ui.game_controls")

STUDIO_STYLE = """
QDialog#gameControlsDialog {
    background-color: #090d16;
    color: #f1f5f9;
    border: 1px solid #1e293b;
}

QFrame.studioHeader {
    background-color: #0b101d;
    border-bottom: 1px solid #1e293b;
    min-height: 48px;
    max-height: 48px;
    padding: 0 16px;
}

QLabel#dialogTitle {
    color: #ffffff;
    font-size: 14px;
    font-weight: 700;
}

QLabel#dialogSubtitle {
    color: #06b6d4;
    font-size: 11px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#dialogBadge {
    background-color: #131b2e;
    color: #10b981;
    border: 1px solid #1e293b;
    border-radius: 4px;
    font-size: 10px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    padding: 2px 6px;
}

QFrame.glassCard {
    background-color: #0e1526;
    border: 1px solid #1e293b;
    border-radius: 8px;
    padding: 12px;
}

QLabel.cardTitle {
    color: #94a3b8;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

QLabel.valBadge {
    color: #06b6d4;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    font-size: 11px;
    font-weight: 600;
}

QSlider::groove:horizontal {
    height: 4px;
    background: #1e293b;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: #06b6d4;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #06b6d4;
    width: 14px;
    margin-top: -5px;
    margin-bottom: -5px;
    border-radius: 7px;
}

QSlider::handle:horizontal:hover {
    background: #06b6d4;
    border: 2px solid #ffffff;
}

QComboBox {
    background-color: #131b2e;
    color: #f1f5f9;
    border: 1px solid #1e293b;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 500;
}

QComboBox:hover {
    border: 1px solid #334155;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QComboBox QAbstractItemView {
    background-color: #0e1526;
    color: #f1f5f9;
    selection-background-color: #131b2e;
    selection-color: #06b6d4;
    border: 1px solid #1e293b;
    padding: 4px;
}

QCheckBox {
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 500;
    spacing: 8px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    background-color: #131b2e;
    border: 1px solid #334155;
    border-radius: 4px;
}

QCheckBox::indicator:checked {
    background-color: #10b981;
    border: 1px solid #10b981;
}

QPushButton.primaryBtn {
    background-color: #10b981;
    color: #ffffff;
    font-size: 12px;
    font-weight: 600;
    border: none;
    border-radius: 6px;
    padding: 7px 18px;
    min-height: 22px;
}

QPushButton.primaryBtn:hover {
    background-color: #059669;
}

QPushButton.secondaryBtn {
    background-color: #131b2e;
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 500;
    border: 1px solid #1e293b;
    border-radius: 6px;
    padding: 7px 16px;
    min-height: 22px;
}

QPushButton.secondaryBtn:hover {
    background-color: #1e293b;
    color: #ffffff;
}

QPushButton.dangerBtn {
    background-color: rgba(239, 68, 68, 0.1);
    color: #f87171;
    font-size: 12px;
    font-weight: 500;
    border: 1px solid rgba(239, 68, 68, 0.3);
    border-radius: 6px;
    padding: 7px 14px;
    min-height: 22px;
}

QPushButton.dangerBtn:hover {
    background-color: rgba(239, 68, 68, 0.2);
    color: #ffffff;
}
"""


class InteractivePreviewStage(QWidget if PYSIDE_AVAILABLE else object):
    """
    Visual 16:9 phone mockup canvas showing real-time WASD joystick & action nodes.
    Supports clicking and dragging directly inside the preview.
    """
    position_changed = Signal(float, float)  # rel_x, rel_y

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required")
        super().__init__(parent)
        self.setMinimumSize(420, 260)
        self.setMouseTracking(True)
        self.setStyleSheet("background-color: #04060a; border-radius: 8px; border: 1px solid #1e293b;")

        self.rel_x: float = 0.18
        self.rel_y: float = 0.72
        self.radius_norm: float = 0.11
        self.opacity: float = 0.65
        self.profile: str = "rpg"
        self.extra_keys_enabled: bool = True
        self._dragging: bool = False

    def update_state(self, rel_x: float, rel_y: float, radius: float,
                     opacity: float, profile: str, extra_keys: bool):
        self.rel_x = max(0.05, min(0.95, rel_x))
        self.rel_y = max(0.05, min(0.95, rel_y))
        self.radius_norm = max(0.04, min(0.25, radius))
        self.opacity = max(0.1, min(1.0, opacity))
        self.profile = profile
        self.extra_keys_enabled = extra_keys
        self.update()

    def _get_stage_rect(self) -> QRect:
        w, h = self.width(), self.height()
        target_aspect = 16.0 / 9.0
        cur_aspect = w / max(1, h)
        if cur_aspect > target_aspect:
            rh = h - 24
            rw = int(rh * target_aspect)
        else:
            rw = w - 24
            rh = int(rw / target_aspect)
        rx = (w - rw) // 2
        ry = (h - rh) // 2
        return QRect(rx, ry, rw, rh)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        stage = self._get_stage_rect()

        # Phone mockup container
        painter.setBrush(QBrush(QColor(11, 16, 29)))
        painter.setPen(QPen(QColor(30, 41, 59), 1.5))
        painter.drawRoundedRect(stage, 10, 10)

        # Subtle game background grid
        painter.setPen(QPen(QColor(255, 255, 255, 8), 1))
        step = 28
        for x in range(stage.left(), stage.right(), step):
            painter.drawLine(x, stage.top(), x, stage.bottom())
        for y in range(stage.top(), stage.bottom(), step):
            painter.drawLine(stage.left(), y, stage.right(), y)

        # WASD Joystick
        cx = stage.left() + int(self.rel_x * stage.width())
        cy = stage.top() + int(self.rel_y * stage.height())
        r = max(20, int(self.radius_norm * stage.height()))

        alpha_base = int(140 * self.opacity)
        alpha_border = int(220 * self.opacity)
        painter.setBrush(QBrush(QColor(9, 13, 22, alpha_base)))
        painter.setPen(QPen(QColor(0, 210, 255, alpha_border), 2))
        painter.drawEllipse(QPoint(cx, cy), r, r)

        # Crosshairs
        painter.setPen(QPen(QColor(255, 255, 255, int(40 * self.opacity)), 1))
        painter.drawLine(cx - r + 4, cy, cx + r - 4, cy)
        painter.drawLine(cx, cy - r + 4, cx, cy + r - 4)

        # WASD Letters
        font = QFont("Segoe UI", 7, QFont.Weight.Bold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        letters = [("W", cx, cy - r + 8), ("S", cx, cy + r - 8), ("A", cx - r + 8, cy), ("D", cx + r - 8, cy)]
        for ch, kx, ky in letters:
            painter.setPen(QColor(0, 242, 155, int(220 * self.opacity)))
            tw = fm.horizontalAdvance(ch)
            painter.drawText(kx - tw // 2, ky + fm.ascent() // 2, ch)

        # Center knob
        knob_r = max(6, int(r * 0.4))
        painter.setBrush(QBrush(QColor(0, 210, 255, int(180 * self.opacity))))
        painter.setPen(QPen(QColor(255, 255, 255, int(220 * self.opacity)), 1.5))
        painter.drawEllipse(QPoint(cx, cy), knob_r, knob_r)

        # Action Keys if enabled
        if self.extra_keys_enabled:
            prof = GAME_PROFILES.get(self.profile, GAME_PROFILES["rpg"])
            for k_enum, kinfo in prof.get("keys", {}).items():
                kx = stage.left() + int(kinfo["x"] * stage.width())
                ky = stage.top() + int(kinfo["y"] * stage.height())
                kr = max(10, int(kinfo.get("radius", 22) * 0.65))

                painter.setBrush(QBrush(QColor(14, 21, 38, int(180 * self.opacity))))
                painter.setPen(QPen(QColor(0, 242, 155, int(180 * self.opacity)), 1.5))
                painter.drawEllipse(QPoint(kx, ky), kr, kr)
                painter.setPen(QColor(255, 255, 255, int(230 * self.opacity)))
                painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, kinfo["name"][:3])

        # Drag hint text at bottom
        hint_font = QFont("Segoe UI", 8)
        painter.setFont(hint_font)
        painter.setPen(QColor(100, 116, 139))
        painter.drawText(stage.adjusted(0, stage.height() - 20, 0, 0), Qt.AlignmentFlag.AlignCenter, "💡 Geser langsung joystick di atas untuk mengubah tata letak")

    def mousePressEvent(self, event):
        pos = event.pos()
        stage = self._get_stage_rect()
        if stage.contains(pos):
            cx = stage.left() + int(self.rel_x * stage.width())
            cy = stage.top() + int(self.rel_y * stage.height())
            r = max(20, int(self.radius_norm * stage.height()))
            dist = ((pos.x() - cx)**2 + (pos.y() - cy)**2)**0.5
            if dist <= r * 1.5:
                self._dragging = True
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            stage = self._get_stage_rect()
            if stage.width() > 0 and stage.height() > 0:
                rx = (event.pos().x() - stage.left()) / stage.width()
                ry = (event.pos().y() - stage.top()) / stage.height()
                self.rel_x = max(0.06, min(0.94, rx))
                self.rel_y = max(0.06, min(0.94, ry))
                self.position_changed.emit(self.rel_x, self.rel_y)
                self.update()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class GameControlsDialog(QDialog if PYSIDE_AVAILABLE else object):
    """
    Dedicated Game Controls, WASD Keymapper & Overlay HUD Studio.
    Provides sliders for Position X/Y, Radius, Opacity, Profile switching,
    and live preview.
    """

    def __init__(self, settings_manager: SettingsManager, video_widget: Optional[VideoWidget] = None, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required")
        super().__init__(parent)
        self.setObjectName("gameControlsDialog")
        self.setWindowTitle("MirrorDroid — Game Controls & Keymapping Studio")
        self.resize(880, 560)
        self.setStyleSheet(STUDIO_STYLE)

        self.settings_manager = settings_manager
        self.video_widget = video_widget
        self.settings: AppSettings = settings_manager.current

        self._init_ui()
        self._load_values()

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Header Frame
        header = QFrame(self)
        header.setProperty("class", "studioHeader")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 0, 16, 0)
        h_layout.setSpacing(12)

        icon_label = QLabel("🎮", header)
        icon_label.setStyleSheet("font-size: 16px;")
        h_layout.addWidget(icon_label)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_label = QLabel("Game Controls & Keymapping Studio", header)
        title_label.setObjectName("dialogTitle")
        title_col.addWidget(title_label)

        sub_label = QLabel("Konfigurasi Virtual WASD Joystick, Tata Letak, Opasitas & Preset Tombol Aksi", header)
        sub_label.setObjectName("dialogSubtitle")
        title_col.addWidget(sub_label)
        h_layout.addLayout(title_col)

        h_layout.addStretch()

        badge = QLabel("Direct ADB Inject: 0.8ms", header)
        badge.setObjectName("dialogBadge")
        h_layout.addWidget(badge)

        root_layout.addWidget(header)

        # 2. Main Content Split View (Left: Preview Stage, Right: Controls & Sliders)
        content_widget = QWidget(self)
        content_layout = QHBoxLayout(content_widget)
        content_layout.setContentsMargins(16, 16, 16, 16)
        content_layout.setSpacing(16)

        # Left Column: Stage Preview
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        preview_header = QLabel("INTERACTIVE STAGE PREVIEW", content_widget)
        preview_header.setProperty("class", "cardTitle")
        left_col.addWidget(preview_header)

        self.preview_stage = InteractivePreviewStage(content_widget)
        self.preview_stage.position_changed.connect(self._on_stage_position_dragged)
        left_col.addWidget(self.preview_stage, 1)

        # Profile Quick Summary
        self.profile_summary_label = QLabel("", content_widget)
        self.profile_summary_label.setStyleSheet("color: #64748b; font-size: 11px; padding: 4px;")
        self.profile_summary_label.setWordWrap(True)
        left_col.addWidget(self.profile_summary_label)

        content_layout.addLayout(left_col, 5)

        # Right Column: Settings Cards
        right_scroll = QScrollArea(content_widget)
        right_scroll.setWidgetResizable(True)
        right_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 8, 0)
        right_layout.setSpacing(12)

        # Card 1: Master Toggle & Profile
        card_profile = QFrame(right_widget)
        card_profile.setProperty("class", "glassCard")
        cp_layout = QVBoxLayout(card_profile)
        cp_layout.setSpacing(10)

        self.game_mode_cb = QCheckBox("🎮 Aktifkan Game Mode WASD (F10)", card_profile)
        self.game_mode_cb.setStyleSheet("color: #00f29b; font-weight: 700; font-size: 13px;")
        self.game_mode_cb.toggled.connect(self._on_control_changed)
        cp_layout.addWidget(self.game_mode_cb)

        lbl_prof = QLabel("GAME PRESET / PROFIL:", card_profile)
        lbl_prof.setProperty("class", "cardTitle")
        cp_layout.addWidget(lbl_prof)

        self.profile_combo = QComboBox(card_profile)
        self.profile_combo.addItem("🎮 Action RPG (Honkai: Star Rail / Genshin)", "rpg")
        self.profile_combo.addItem("🎯 Battle Royale / FPS (PUBG Mobile / Free Fire)", "fps")
        self.profile_combo.addItem("⚔ MOBA (Mobile Legends / Wild Rift)", "moba")
        self.profile_combo.addItem("🛠 Custom Key Mapping", "custom")
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        cp_layout.addWidget(self.profile_combo)

        right_layout.addWidget(card_profile)

        # Card 2: Joystick Positioning & Geometry
        card_pos = QFrame(right_widget)
        card_pos.setProperty("class", "glassCard")
        cpos_layout = QVBoxLayout(card_pos)
        cpos_layout.setSpacing(10)

        lbl_geo = QLabel("TATA LETAK & UKURAN WASD", card_pos)
        lbl_geo.setProperty("class", "cardTitle")
        cpos_layout.addWidget(lbl_geo)

        # X Slider
        x_row = QHBoxLayout()
        x_lbl = QLabel("Posisi Horisontal (X):", card_pos)
        x_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        x_row.addWidget(x_lbl)
        self.x_val_label = QLabel("18%", card_pos)
        self.x_val_label.setProperty("class", "valBadge")
        x_row.addWidget(self.x_val_label)
        cpos_layout.addLayout(x_row)

        self.x_slider = QSlider(Qt.Orientation.Horizontal, card_pos)
        self.x_slider.setRange(5, 95)
        self.x_slider.setValue(18)
        self.x_slider.valueChanged.connect(self._on_x_slider_changed)
        cpos_layout.addWidget(self.x_slider)

        # Y Slider
        y_row = QHBoxLayout()
        y_lbl = QLabel("Posisi Vertikal (Y):", card_pos)
        y_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        y_row.addWidget(y_lbl)
        self.y_val_label = QLabel("72%", card_pos)
        self.y_val_label.setProperty("class", "valBadge")
        y_row.addWidget(self.y_val_label)
        cpos_layout.addLayout(y_row)

        self.y_slider = QSlider(Qt.Orientation.Horizontal, card_pos)
        self.y_slider.setRange(5, 95)
        self.y_slider.setValue(72)
        self.y_slider.valueChanged.connect(self._on_y_slider_changed)
        cpos_layout.addWidget(self.y_slider)

        # Radius / Size Slider
        r_row = QHBoxLayout()
        r_lbl = QLabel("Ukuran / Radius Lingkaran:", card_pos)
        r_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        r_row.addWidget(r_lbl)
        self.r_val_label = QLabel("64 px", card_pos)
        self.r_val_label.setProperty("class", "valBadge")
        r_row.addWidget(self.r_val_label)
        cpos_layout.addLayout(r_row)

        self.r_slider = QSlider(Qt.Orientation.Horizontal, card_pos)
        self.r_slider.setRange(5, 22)  # maps to 0.05 to 0.22 normalized height
        self.r_slider.setValue(11)
        self.r_slider.valueChanged.connect(self._on_r_slider_changed)
        cpos_layout.addWidget(self.r_slider)

        right_layout.addWidget(card_pos)

        # Card 3: HUD Appearance & Opacity
        card_vis = QFrame(right_widget)
        card_vis.setProperty("class", "glassCard")
        cvis_layout = QVBoxLayout(card_vis)
        cvis_layout.setSpacing(10)

        lbl_vis = QLabel("TAMPILAN & OPASITAS HUD", card_vis)
        lbl_vis.setProperty("class", "cardTitle")
        cvis_layout.addWidget(lbl_vis)

        op_row = QHBoxLayout()
        op_lbl = QLabel("Opasitas Transparansi Overlay:", card_vis)
        op_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        op_row.addWidget(op_lbl)
        self.op_val_label = QLabel("65%", card_vis)
        self.op_val_label.setProperty("class", "valBadge")
        op_row.addWidget(self.op_val_label)
        cvis_layout.addLayout(op_row)

        self.op_slider = QSlider(Qt.Orientation.Horizontal, card_vis)
        self.op_slider.setRange(10, 100)
        self.op_slider.setValue(65)
        self.op_slider.valueChanged.connect(self._on_op_slider_changed)
        cvis_layout.addWidget(self.op_slider)

        self.extra_keys_cb = QCheckBox("Tampilkan Tombol Aksi di Layar (Space, Shift, Q, E)", card_vis)
        self.extra_keys_cb.toggled.connect(self._on_control_changed)
        cvis_layout.addWidget(self.extra_keys_cb)

        right_layout.addWidget(card_vis)
        right_layout.addStretch()

        right_scroll.setWidget(right_widget)
        content_layout.addWidget(right_scroll, 6)

        root_layout.addWidget(content_widget, 1)

        # 3. Footer Action Buttons
        footer = QFrame(self)
        footer.setStyleSheet("background-color: #0b101d; border-top: 1px solid #1e293b; min-height: 48px; max-height: 48px; padding: 0 16px;")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(16, 0, 16, 0)
        f_layout.setSpacing(10)

        self.reset_btn = QPushButton("↺ Reset ke Default", footer)
        self.reset_btn.setProperty("class", "dangerBtn")
        self.reset_btn.clicked.connect(self._on_reset_defaults)
        f_layout.addWidget(self.reset_btn)

        f_layout.addStretch()

        self.cancel_btn = QPushButton("Batal", footer)
        self.cancel_btn.setProperty("class", "secondaryBtn")
        self.cancel_btn.clicked.connect(self.reject)
        f_layout.addWidget(self.cancel_btn)

        self.save_btn = QPushButton("✔ Terapkan & Simpan", footer)
        self.save_btn.setProperty("class", "primaryBtn")
        self.save_btn.clicked.connect(self._on_save_clicked)
        f_layout.addWidget(self.save_btn)

        root_layout.addWidget(footer)

    def _load_values(self):
        s = self.settings
        self.game_mode_cb.setChecked(s.game_mode)

        idx = self.profile_combo.findData(s.joystick_profile)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)

        self.x_slider.setValue(int(s.joystick_x * 100))
        self.y_slider.setValue(int(s.joystick_y * 100))
        self.r_slider.setValue(int(s.joystick_radius * 100))
        self.op_slider.setValue(int(s.joystick_opacity * 100))
        self.extra_keys_cb.setChecked(s.extra_keys_enabled)

        self._update_labels_and_preview()

    def _on_x_slider_changed(self, val: int):
        self.x_val_label.setText(f"{val}%")
        self._sync_preview()

    def _on_y_slider_changed(self, val: int):
        self.y_val_label.setText(f"{val}%")
        self._sync_preview()

    def _on_r_slider_changed(self, val: int):
        px = int(val * 5.8)
        self.r_val_label.setText(f"{px} px")
        self._sync_preview()

    def _on_op_slider_changed(self, val: int):
        self.op_val_label.setText(f"{val}%")
        self._sync_preview()

    def _on_profile_changed(self, index: int):
        prof_key = self.profile_combo.currentData()
        if prof_key == "rpg":
            self.profile_summary_label.setText("🎮 RPG Action: WASD bergerak • Space: Lompat/Menghindar • Shift: Lari Cepat • Q/E: Skill Karakter • Klik Mouse Kiri: Menyerang")
        elif prof_key == "fps":
            self.profile_summary_label.setText("🎯 FPS: WASD bergerak • Space: Lompat • Shift: Sprint • C: Jongkok • Z: Tiarap • R: Reload • Klik Kiri: Menembak")
        elif prof_key == "moba":
            self.profile_summary_label.setText("⚔ MOBA: WASD analog kiri • Space: Basic Attack • Q/W/E: Skill 1, 2, Ultimate")
        else:
            self.profile_summary_label.setText("🛠 Custom: Bebas atur letak WASD dan opasitas sesuai kebutuhan game Anda.")
        self._sync_preview()

    def _on_control_changed(self):
        self._sync_preview()

    def _on_stage_position_dragged(self, rx: float, ry: float):
        self.x_slider.blockSignals(True)
        self.y_slider.blockSignals(True)
        self.x_slider.setValue(int(rx * 100))
        self.y_slider.setValue(int(ry * 100))
        self.x_val_label.setText(f"{int(rx * 100)}%")
        self.y_val_label.setText(f"{int(ry * 100)}%")
        self.x_slider.blockSignals(False)
        self.y_slider.blockSignals(False)
        self._sync_preview()

    def _update_labels_and_preview(self):
        self.x_val_label.setText(f"{self.x_slider.value()}%")
        self.y_val_label.setText(f"{self.y_slider.value()}%")
        self.r_val_label.setText(f"{int(self.r_slider.value() * 5.8)} px")
        self.op_val_label.setText(f"{self.op_slider.value()}%")
        self._on_profile_changed(self.profile_combo.currentIndex())
        self._sync_preview()

    def _sync_preview(self):
        rx = self.x_slider.value() / 100.0
        ry = self.y_slider.value() / 100.0
        rr = self.r_slider.value() / 100.0
        op = self.op_slider.value() / 100.0
        prof = self.profile_combo.currentData()
        extra = self.extra_keys_cb.isChecked()

        self.preview_stage.update_state(rx, ry, rr, op, prof, extra)

        # Apply live update to video_widget if available for real-time visual feedback!
        if self.video_widget:
            self.video_widget.update_game_settings(rx, ry, rr, op, prof, extra)
            self.video_widget.set_game_mode(self.game_mode_cb.isChecked())

    def _on_reset_defaults(self):
        self.game_mode_cb.setChecked(True)
        self.profile_combo.setCurrentIndex(0)
        self.x_slider.setValue(18)
        self.y_slider.setValue(72)
        self.r_slider.setValue(11)
        self.op_slider.setValue(65)
        self.extra_keys_cb.setChecked(True)
        self._update_labels_and_preview()

    def _on_save_clicked(self):
        s = self.settings
        s.game_mode = self.game_mode_cb.isChecked()
        s.joystick_profile = self.profile_combo.currentData()
        s.joystick_x = self.x_slider.value() / 100.0
        s.joystick_y = self.y_slider.value() / 100.0
        s.joystick_radius = self.r_slider.value() / 100.0
        s.joystick_opacity = self.op_slider.value() / 100.0
        s.extra_keys_enabled = self.extra_keys_cb.isChecked()

        self.settings_manager.save(s)

        if self.video_widget:
            self.video_widget.update_game_settings(
                s.joystick_x, s.joystick_y, s.joystick_radius,
                s.joystick_opacity, s.joystick_profile, s.extra_keys_enabled
            )
            self.video_widget.set_game_mode(s.game_mode)

        self.accept()

