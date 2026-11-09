# client/ui/game_controls_dialog.py
# MirrorDroid Game Controls & Keymapping Studio Dialog.
# Configures Virtual WASD Joystick, HUD Opacity, Button Size, Profile presets,
# custom button management, and launches the live On-Screen Keymapper editor.

import logging
from typing import Optional, Tuple, Dict, List, Any

try:
    from PySide6.QtCore import Qt, QRect, QPoint, Signal
    from PySide6.QtGui import QColor, QFont, QPainter, QPen, QBrush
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
        QScrollArea,
        QInputDialog,
        QMessageBox,
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class QDialog:
        def __init__(self, *args, **kwargs): pass
    class QWidget: pass

from client.settings import SettingsManager, AppSettings, DEFAULT_KEYMAPS
from client.ui.video_widget import GAME_PROFILES, VideoWidget, key_name_to_qt, qt_to_key_name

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

QFrame.heroCard {
    background-color: #0c162d;
    border: 1px solid #00d2ff;
    border-radius: 10px;
    padding: 12px 16px;
}

QPushButton.heroBtn {
    background-color: #00d2ff;
    color: #040814;
    font-size: 13px;
    font-weight: 700;
    border: none;
    border-radius: 7px;
    padding: 9px 18px;
    min-height: 28px;
}

QPushButton.heroBtn:hover {
    background-color: #38bdf8;
    color: #000000;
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

QFrame.buttonItem {
    background-color: #10172a;
    border: 1px solid #1e293b;
    border-radius: 6px;
    padding: 4px 8px;
}

QPushButton.delBtn {
    background-color: rgba(239, 68, 68, 0.15);
    border: 1px solid rgba(239, 68, 68, 0.4);
    border-radius: 4px;
    color: #f87171;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
}

QPushButton.delBtn:hover {
    background-color: rgba(239, 68, 68, 0.3);
    color: #ffffff;
}

QPushButton.addBtn {
    background-color: #132238;
    border: 1px dashed #00f29b;
    border-radius: 6px;
    color: #00f29b;
    font-size: 11px;
    font-weight: 600;
    padding: 6px 12px;
}

QPushButton.addBtn:hover {
    background-color: rgba(0, 242, 155, 0.15);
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
    Supports dragging joystick in preview for instant feedback.
    """
    position_changed = Signal(float, float)  # rel_x, rel_y

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required")
        super().__init__(parent)
        self.setMinimumSize(380, 240)
        self.setMouseTracking(True)
        self.setStyleSheet("background-color: #04060a; border-radius: 8px; border: 1px solid #1e293b;")

        self.rel_x: float = 0.18
        self.rel_y: float = 0.72
        self.radius_norm: float = 0.11
        self.opacity: float = 0.65
        self.profile: str = "roblox"
        self.extra_keys_enabled: bool = True
        self.buttons: List[Dict[str, Any]] = []
        self._dragging: bool = False

    def update_state(self, rel_x: float, rel_y: float, radius: float,
                     opacity: float, profile: str, extra_keys: bool,
                     buttons: Optional[List[Dict[str, Any]]] = None):
        self.rel_x = max(0.05, min(0.95, rel_x))
        self.rel_y = max(0.05, min(0.95, rel_y))
        self.radius_norm = max(0.04, min(0.25, radius))
        self.opacity = max(0.1, min(1.0, opacity))
        self.profile = profile
        self.extra_keys_enabled = extra_keys
        if buttons is not None:
            self.buttons = list(buttons)
        self.update()

    def _get_stage_rect(self) -> QRect:
        w, h = self.width(), self.height()
        target_aspect = 16.0 / 9.0
        cur_aspect = w / max(1, h)
        if cur_aspect > target_aspect:
            rh = h - 20
            rw = int(rh * target_aspect)
        else:
            rw = w - 20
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

        # Background grid
        painter.setPen(QPen(QColor(255, 255, 255, 8), 1))
        step = 28
        for x in range(stage.left(), stage.right(), step):
            painter.drawLine(x, stage.top(), x, stage.bottom())
        for y in range(stage.top(), stage.bottom(), step):
            painter.drawLine(stage.left(), y, stage.right(), y)

        # WASD Joystick
        cx = stage.left() + int(self.rel_x * stage.width())
        cy = stage.top() + int(self.rel_y * stage.height())
        r = max(18, int(self.radius_norm * stage.height()))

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
        letters = [("W", cx, cy - r + 7), ("S", cx, cy + r - 7), ("A", cx - r + 7, cy), ("D", cx + r - 7, cy)]
        for ch, kx, ky in letters:
            painter.setPen(QColor(0, 242, 155, int(220 * self.opacity)))
            tw = fm.horizontalAdvance(ch)
            painter.drawText(kx - tw // 2, ky + fm.ascent() // 2, ch)

        # Center knob
        knob_r = max(6, int(r * 0.38))
        painter.setBrush(QBrush(QColor(0, 210, 255, int(180 * self.opacity))))
        painter.setPen(QPen(QColor(255, 255, 255, int(220 * self.opacity)), 1.5))
        painter.drawEllipse(QPoint(cx, cy), knob_r, knob_r)

        # Action Keys
        if self.extra_keys_enabled:
            for b in self.buttons:
                kx = stage.left() + int(b.get("x", 0.5) * stage.width())
                ky = stage.top() + int(b.get("y", 0.5) * stage.height())
                kr = max(9, int(b.get("radius", 22) * 0.55))

                painter.setBrush(QBrush(QColor(14, 21, 38, int(180 * self.opacity))))
                painter.setPen(QPen(QColor(0, 242, 155, int(180 * self.opacity)), 1.5))
                painter.drawEllipse(QPoint(kx, ky), kr, kr)
                painter.setPen(QColor(255, 255, 255, int(230 * self.opacity)))
                painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, b.get("key", "")[:3])

        # Drag hint text at bottom
        hint_font = QFont("Segoe UI", 7)
        painter.setFont(hint_font)
        painter.setPen(QColor(100, 116, 139))
        painter.drawText(stage.adjusted(0, stage.height() - 18, 0, 0), Qt.AlignmentFlag.AlignCenter, "💡 Gunakan tombol 'Atur di Layar' untuk memindahkan tombol secara visual")

    def mousePressEvent(self, event):
        pos = event.pos()
        stage = self._get_stage_rect()
        if stage.contains(pos):
            cx = stage.left() + int(self.rel_x * stage.width())
            cy = stage.top() + int(self.rel_y * stage.height())
            r = max(18, int(self.radius_norm * stage.height()))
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
    Dedicated Game Controls & Keymapping Studio Dialog.
    Simplified as requested:
    - No blind X/Y coordinate sliders!
    - Direct launcher for live On-Screen Keymapper editor.
    - Profile selection (Roblox, Honkai / Action RPG, FPS, MOBA, Custom).
    - Opacity & button size controls.
    - User-defined buttons list with Add and Delete.
    """

    def __init__(self, settings_manager: SettingsManager, video_widget: Optional[VideoWidget] = None, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 required")
        super().__init__(parent)
        self.setObjectName("gameControlsDialog")
        self.setWindowTitle("MirrorDroid — Game Controls & Keymapping Studio")
        self.resize(900, 600)
        self.setStyleSheet(STUDIO_STYLE)

        self.settings_manager = settings_manager
        self.video_widget = video_widget
        self.settings: AppSettings = settings_manager.current
        self.current_keymap: Dict[str, Any] = {}
        self.current_buttons: List[Dict[str, Any]] = []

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

        sub_label = QLabel("Atur Opasitas HUD, Profil Preset & Buka Editor Visual di Layar", header)
        sub_label.setObjectName("dialogSubtitle")
        title_col.addWidget(sub_label)
        h_layout.addLayout(title_col)

        h_layout.addStretch()

        badge = QLabel("Direct ADB Inject: 0.8ms", header)
        badge.setObjectName("dialogBadge")
        h_layout.addWidget(badge)

        root_layout.addWidget(header)

        # 2. Main Content Split View (Left: Preview & Hero Launch, Right: Settings Cards)
        content_widget = QWidget(self)
        content_layout = QHBoxLayout(content_widget)
        content_layout.setContentsMargins(16, 16, 16, 16)
        content_layout.setSpacing(16)

        # Left Column: Hero Action + Stage Preview
        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        # Hero Action Card: Launch On-Screen Editor
        hero_card = QFrame(content_widget)
        hero_card.setProperty("class", "heroCard")
        hc_layout = QVBoxLayout(hero_card)
        hc_layout.setSpacing(8)

        hc_title = QLabel("🎯 MODE ATUR TOMBOL DI LAYAR LANGSUNG", hero_card)
        hc_title.setStyleSheet("color: #00d2ff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        hc_layout.addWidget(hc_title)

        hc_desc = QLabel("Pindahkan tombol Space, Shift, E, 1, 2, 3 dan WASD langsung di atas tombol game Anda secara visual.", hero_card)
        hc_desc.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        hc_desc.setWordWrap(True)
        hc_layout.addWidget(hc_desc)

        self.launch_editor_btn = QPushButton("🎯 Buka Mode Atur di Layar Sekarang", hero_card)
        self.launch_editor_btn.setProperty("class", "heroBtn")
        self.launch_editor_btn.clicked.connect(self._on_launch_on_screen_editor)
        hc_layout.addWidget(self.launch_editor_btn)

        left_col.addWidget(hero_card)

        # Stage Preview
        preview_header = QLabel("PRATINJAU LAYOUT VIRTUAL", content_widget)
        preview_header.setProperty("class", "cardTitle")
        left_col.addWidget(preview_header)

        self.preview_stage = InteractivePreviewStage(content_widget)
        self.preview_stage.position_changed.connect(self._on_stage_position_dragged)
        left_col.addWidget(self.preview_stage, 1)

        self.profile_summary_label = QLabel("", content_widget)
        self.profile_summary_label.setStyleSheet("color: #64748b; font-size: 11px; padding: 2px;")
        self.profile_summary_label.setWordWrap(True)
        left_col.addWidget(self.profile_summary_label)

        content_layout.addLayout(left_col, 5)

        # Right Column: Settings Cards with Scroll Area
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
        self.profile_combo.addItem("🎮 Roblox (WASD + Space + Shift + E + Q + F + Hotbar 1, 2, 3)", "roblox")
        self.profile_combo.addItem("⚔ Action RPG (Honkai: Star Rail / Genshin)", "rpg")
        self.profile_combo.addItem("🎯 Battle Royale / FPS (PUBG Mobile / Free Fire)", "fps")
        self.profile_combo.addItem("🛡 MOBA (Mobile Legends / Wild Rift)", "moba")
        self.profile_combo.addItem("🛠 Custom Key Mapping", "custom")
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        cp_layout.addWidget(self.profile_combo)

        right_layout.addWidget(card_profile)

        # Card 2: Appearance & Opacity
        card_vis = QFrame(right_widget)
        card_vis.setProperty("class", "glassCard")
        cvis_layout = QVBoxLayout(card_vis)
        cvis_layout.setSpacing(10)

        lbl_vis = QLabel("TAMPILAN & OPASITAS HUD", card_vis)
        lbl_vis.setProperty("class", "cardTitle")
        cvis_layout.addWidget(lbl_vis)

        # Opacity Slider
        op_row = QHBoxLayout()
        op_lbl = QLabel("Opasitas Transparansi:", card_vis)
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

        # Button Size Scale Slider
        size_row = QHBoxLayout()
        size_lbl = QLabel("Ukuran Tombol Aksi:", card_vis)
        size_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        size_row.addWidget(size_lbl)
        self.size_val_label = QLabel("100%", card_vis)
        self.size_val_label.setProperty("class", "valBadge")
        size_row.addWidget(self.size_val_label)
        cvis_layout.addLayout(size_row)

        self.size_slider = QSlider(Qt.Orientation.Horizontal, card_vis)
        self.size_slider.setRange(60, 160)
        self.size_slider.setValue(100)
        self.size_slider.valueChanged.connect(self._on_size_slider_changed)
        cvis_layout.addWidget(self.size_slider)

        # WASD Radius Slider
        r_row = QHBoxLayout()
        r_lbl = QLabel("Ukuran Analog WASD:", card_vis)
        r_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        r_row.addWidget(r_lbl)
        self.r_val_label = QLabel("64 px", card_vis)
        self.r_val_label.setProperty("class", "valBadge")
        r_row.addWidget(self.r_val_label)
        cvis_layout.addLayout(r_row)

        self.r_slider = QSlider(Qt.Orientation.Horizontal, card_vis)
        self.r_slider.setRange(6, 22)
        self.r_slider.setValue(11)
        self.r_slider.valueChanged.connect(self._on_r_slider_changed)
        cvis_layout.addWidget(self.r_slider)

        self.extra_keys_cb = QCheckBox("Tampilkan Tombol Aksi di Layar", card_vis)
        self.extra_keys_cb.toggled.connect(self._on_control_changed)
        cvis_layout.addWidget(self.extra_keys_cb)

        right_layout.addWidget(card_vis)

        # Card 3: Custom Buttons Management
        card_buttons = QFrame(right_widget)
        card_buttons.setProperty("class", "glassCard")
        cb_layout = QVBoxLayout(card_buttons)
        cb_layout.setSpacing(8)

        btn_header_row = QHBoxLayout()
        lbl_btns = QLabel("TOMBOL DALAM PROFIL INI", card_buttons)
        lbl_btns.setProperty("class", "cardTitle")
        btn_header_row.addWidget(lbl_btns)

        self.add_button_btn = QPushButton("+ Tambah Tombol Baru", card_buttons)
        self.add_button_btn.setProperty("class", "addBtn")
        self.add_button_btn.clicked.connect(self._on_add_custom_button)
        btn_header_row.addWidget(self.add_button_btn)
        cb_layout.addLayout(btn_header_row)

        self.buttons_container = QWidget(card_buttons)
        self.buttons_list_layout = QVBoxLayout(self.buttons_container)
        self.buttons_list_layout.setContentsMargins(0, 4, 0, 4)
        self.buttons_list_layout.setSpacing(4)
        cb_layout.addWidget(self.buttons_container)

        right_layout.addWidget(card_buttons)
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

        self.reset_btn = QPushButton("↺ Reset Profil ini ke Default", footer)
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
        else:
            self.profile_combo.setCurrentIndex(0)

        self.op_slider.setValue(int(s.joystick_opacity * 100))
        self.r_slider.setValue(int(s.joystick_radius * 100))
        self.size_slider.setValue(int(getattr(s, 'button_radius_scale', 1.0) * 100))
        self.extra_keys_cb.setChecked(s.extra_keys_enabled)

        self._load_profile_data(self.profile_combo.currentData())

    def _load_profile_data(self, prof_key: str):
        keymap = self.settings_manager.get_keymap(prof_key)
        if not keymap:
            keymap = DEFAULT_KEYMAPS.get(prof_key, DEFAULT_KEYMAPS.get("roblox", {}))
        self.current_keymap = dict(keymap)
        self.current_buttons = [dict(b) for b in keymap.get("buttons", [])]

        if "wasd" in keymap:
            w = keymap["wasd"]
            self.r_slider.setValue(int(float(w.get("radius", 0.11)) * 100))

        self._rebuild_buttons_list()
        self._update_labels_and_preview()

    def _rebuild_buttons_list(self):
        # Clear existing items
        while self.buttons_list_layout.count():
            item = self.buttons_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for idx, btn in enumerate(self.current_buttons):
            row = QFrame()
            row.setProperty("class", "buttonItem")
            r_lay = QHBoxLayout(row)
            r_lay.setContentsMargins(8, 4, 8, 4)
            r_lay.setSpacing(10)

            k_lbl = QLabel(f"Tombol: <b>{btn.get('key', '?')}</b>", row)
            k_lbl.setStyleSheet("color: #f1f5f9; font-size: 11px;")
            r_lay.addWidget(k_lbl)

            pos_lbl = QLabel(f"Posisi: {int(btn.get('x', 0.5)*100)}%, {int(btn.get('y', 0.5)*100)}%", row)
            pos_lbl.setStyleSheet("color: #64748b; font-size: 10px; font-family: monospace;")
            r_lay.addWidget(pos_lbl)

            r_lay.addStretch()

            del_btn = QPushButton("✕ Hapus", row)
            del_btn.setProperty("class", "delBtn")
            del_btn.clicked.connect(lambda checked=False, i=idx: self._on_delete_button(i))
            r_lay.addWidget(del_btn)

            self.buttons_list_layout.addWidget(row)

    def _on_delete_button(self, idx: int):
        if 0 <= idx < len(self.current_buttons):
            self.current_buttons.pop(idx)
            self._rebuild_buttons_list()
            self._sync_preview()

    def _on_add_custom_button(self):
        text, ok = QInputDialog.getText(
            self, "Tambah Tombol Baru",
            "Masukkan nama tombol keyboard (contoh: Space, Shift, E, Q, R, C, 1, 2):"
        )
        if ok and text.strip():
            key_name = text.strip()
            new_btn = {
                "id": f"btn_{len(self.current_buttons) + 1}",
                "key": key_name,
                "name": key_name,
                "x": 0.5,
                "y": 0.5,
                "radius": 22
            }
            self.current_buttons.append(new_btn)
            self._rebuild_buttons_list()
            self._sync_preview()

    def _on_r_slider_changed(self, val: int):
        px = int(val * 5.8)
        self.r_val_label.setText(f"{px} px")
        self._sync_preview()

    def _on_op_slider_changed(self, val: int):
        self.op_val_label.setText(f"{val}%")
        self._sync_preview()

    def _on_size_slider_changed(self, val: int):
        self.size_val_label.setText(f"{val}%")
        self._sync_preview()

    def _on_profile_changed(self, index: int):
        prof_key = self.profile_combo.currentData()
        descriptions = {
            "roblox": "🎮 Roblox: WASD bergerak • Space: Lompat • Shift: Sprint • E/Q/F: Interaksi • 1/2/3: Hotbar Alat",
            "rpg": "⚔ Action RPG: WASD bergerak • Space: Lompat/Menghindar • Shift: Lari Cepat • Q/E: Skill Karakter",
            "fps": "🎯 Battle Royale / FPS: WASD bergerak • Space: Lompat • Shift: Sprint • C: Jongkok • Z: Tiarap • R: Reload",
            "moba": "🛡 MOBA: WASD analog kiri • Space: Attack • Q/W/E: Skill 1, 2, Ultimate",
            "custom": "🛠 Custom: Bebas atur tombol dan letak sesuai kebutuhan game Anda."
        }
        self.profile_summary_label.setText(descriptions.get(prof_key, ""))
        self._load_profile_data(prof_key)

    def _on_control_changed(self):
        self._sync_preview()

    def _on_stage_position_dragged(self, rx: float, ry: float):
        if "wasd" not in self.current_keymap:
            self.current_keymap["wasd"] = {}
        self.current_keymap["wasd"]["x"] = rx
        self.current_keymap["wasd"]["y"] = ry
        self._sync_preview()

    def _update_labels_and_preview(self):
        self.r_val_label.setText(f"{int(self.r_slider.value() * 5.8)} px")
        self.op_val_label.setText(f"{self.op_slider.value()}%")
        self.size_val_label.setText(f"{self.size_slider.value()}%")
        self._sync_preview()

    def _sync_preview(self):
        w = self.current_keymap.get("wasd", {})
        rx = float(w.get("x", 0.18))
        ry = float(w.get("y", 0.72))
        rr = self.r_slider.value() / 100.0
        op = self.op_slider.value() / 100.0
        prof = self.profile_combo.currentData()
        extra = self.extra_keys_cb.isChecked()
        btn_scale = self.size_slider.value() / 100.0

        self.preview_stage.update_state(rx, ry, rr, op, prof, extra, self.current_buttons)

        if self.video_widget:
            self.video_widget.active_buttons = [dict(b) for b in self.current_buttons]
            self.video_widget._update_button_map()
            self.video_widget.update_game_settings(rx, ry, rr, op, prof, extra, btn_scale)
            self.video_widget.set_game_mode(self.game_mode_cb.isChecked())

    def _on_launch_on_screen_editor(self):
        """Saves current choices and immediately opens the On-Screen Keymapper editor."""
        self._apply_current_settings()
        self.accept()
        if self.video_widget:
            self.video_widget.toggle_keymapper_edit_mode(True)

    def _on_reset_defaults(self):
        prof_key = self.profile_combo.currentData()
        default_data = DEFAULT_KEYMAPS.get(prof_key, DEFAULT_KEYMAPS.get("roblox", {}))
        self.current_keymap = dict(default_data)
        self.current_buttons = [dict(b) for b in default_data.get("buttons", [])]
        self.settings_manager.save_keymap(prof_key, default_data)
        self._load_profile_data(prof_key)

    def _apply_current_settings(self):
        s = self.settings
        prof = self.profile_combo.currentData()
        s.game_mode = self.game_mode_cb.isChecked()
        s.joystick_profile = prof
        s.joystick_radius = self.r_slider.value() / 100.0
        s.joystick_opacity = self.op_slider.value() / 100.0
        s.extra_keys_enabled = self.extra_keys_cb.isChecked()
        s.button_radius_scale = self.size_slider.value() / 100.0

        # Update keymap dict with current buttons and wasd
        if "wasd" not in self.current_keymap:
            self.current_keymap["wasd"] = {}
        self.current_keymap["wasd"]["radius"] = s.joystick_radius
        self.current_keymap["buttons"] = self.current_buttons
        self.settings_manager.save_keymap(prof, self.current_keymap)
        self.settings_manager.save(s)

        if self.video_widget:
            btn_scale = self.size_slider.value() / 100.0
            self.video_widget.active_buttons = [dict(b) for b in self.current_buttons]
            self.video_widget._update_button_map()
            self.video_widget.update_game_settings(
                float(self.current_keymap["wasd"].get("x", s.joystick_x)),
                float(self.current_keymap["wasd"].get("y", s.joystick_y)),
                s.joystick_radius,
                s.joystick_opacity,
                s.joystick_profile,
                s.extra_keys_enabled,
                btn_scale
            )
            self.video_widget.set_game_mode(s.game_mode)

    def _on_save_clicked(self):
        self._apply_current_settings()
        self.accept()
