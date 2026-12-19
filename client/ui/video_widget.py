# client/ui/video_widget.py
# High-performance video rendering widget for MirrorDroid.
# Renders decoded frames with aspect-ratio preservation (letterboxing),
# tracks FPS and end-to-end latency, and calculates touch/mouse coordinates.
# Optimized for low-CPU (potato laptop) operation.

import math
import sys
import time
from typing import Optional, Tuple, Dict, List, Any

try:
    from PySide6.QtCore import Qt, QRect, QPoint, Signal, QTimer
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPaintEvent, QPen, QBrush, QPixmap
    from PySide6.QtWidgets import QWidget
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class Signal:
        def __init__(self, *args, **kwargs): pass
        def emit(self, *args, **kwargs): pass
        def connect(self, slot): pass
        def disconnect(self, *args): pass
    class QWidget:
        pass
    class QPaintEvent:
        pass
    class QMouseEvent:
        pass
    class QWheelEvent:
        pass
    class QKeyEvent:
        pass
    class QDragEnterEvent:
        pass
    class QDropEvent:
        pass
    class QPainter:
        pass
    class QPixmap:
        pass
    class QImage:
        pass

from client.decoder import DecodedFrame
from client.settings import DEFAULT_KEYMAPS, SettingsManager


def key_name_to_qt(name: str) -> Optional[int]:
    """Converts a key label string (e.g. 'Space', 'Shift', 'E', '1') to Qt.Key enum."""
    if not name or not PYSIDE_AVAILABLE:
        return None
    s = name.strip().upper()
    if s == "SPACE":
        return Qt.Key.Key_Space
    if s in ("SHIFT", "LSHIFT", "RSHIFT"):
        return Qt.Key.Key_Shift
    if s in ("CTRL", "CONTROL", "LCTRL", "RCTRL"):
        return Qt.Key.Key_Control
    if s in ("ALT", "LALT", "RALT"):
        return Qt.Key.Key_Alt
    if s == "TAB":
        return Qt.Key.Key_Tab
    if s in ("ENTER", "RETURN"):
        return Qt.Key.Key_Return
    if len(s) == 1:
        ch = s[0]
        if '0' <= ch <= '9' or 'A' <= ch <= 'Z':
            return getattr(Qt.Key, f"Key_{ch}", None)
    return None


def qt_to_key_name(qt_key: int) -> str:
    """Converts a Qt.Key integer/enum to a clean display string."""
    if not PYSIDE_AVAILABLE:
        return ""
    if qt_key == Qt.Key.Key_Space:
        return "Space"
    if qt_key in (Qt.Key.Key_Shift, getattr(Qt.Key.Key_Shift, 'value', -1)):
        return "Shift"
    if qt_key in (Qt.Key.Key_Control, getattr(Qt.Key.Key_Control, 'value', -1)):
        return "Ctrl"
    if qt_key in (Qt.Key.Key_Alt, getattr(Qt.Key.Key_Alt, 'value', -1)):
        return "Alt"
    if qt_key in (Qt.Key.Key_Tab, getattr(Qt.Key.Key_Tab, 'value', -1)):
        return "Tab"
    for ch in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        k = getattr(Qt.Key, f"Key_{ch}", None)
        if k is not None:
            val = getattr(k, 'value', k)
            if qt_key == val or qt_key == k:
                return ch
    return ""


GAME_PROFILES = {
    "roblox": DEFAULT_KEYMAPS.get("roblox", {}),
    "rpg": DEFAULT_KEYMAPS.get("rpg", {}),
    "fps": DEFAULT_KEYMAPS.get("fps", {}),
    "moba": DEFAULT_KEYMAPS.get("moba", {}),
    "custom": DEFAULT_KEYMAPS.get("custom", {}),
}


class VideoWidget(QWidget if PYSIDE_AVAILABLE else object):
    """
    Renders decoded Android screen frames with aspect ratio preservation.
    Tracks rendering FPS, display latency, and translates widget coordinates
    to Android screen coordinates.
    """

    # Signals for UI interactions (prepared for Phase 3 input injection)
    mouse_event_signal = Signal(str, int, int, int)  # action, x, y, button
    key_event_signal = Signal(str, int, int)         # action, keycode, metastate
    dimension_changed = Signal(int, int)             # width, height - emitted when frame dims change
    joystick_repositioned = Signal(float, float)     # rel_x, rel_y emitted on drag release
    keymapper_mode_changed = Signal(bool)            # emitted when on-screen editor is toggled
    keymap_saved = Signal(str, dict)                 # profile_name, keymap_dict
    fullscreen_toggle_requested = Signal()           # emitted when F11 or Esc (in fullscreen) is pressed

    def __init__(self, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for VideoWidget")
        super().__init__(parent)

        self._current_image: Optional[QImage] = None
        self._current_frame: Optional[DecodedFrame] = None
        self._device_width = 1080
        self._device_height = 1920

        # Performance and latency metrics
        self._frame_count = 0
        self._fps = 0.0
        self._last_fps_calc_time = time.perf_counter()
        self._last_frame_time = time.perf_counter()
        self._last_latency_ms = 0.0
        self._average_latency_ms = 0.0
        self._latency_samples = []
        self._paint_count = 0

        # HUD configuration
        self.show_hud = True
        self._hud_font: Optional[QFont] = None  # Cached HUD font
        self._overlay_message: Optional[str] = None
        self._overlay_font: Optional[QFont] = None

        # Input and control integration
        self.control_manager = None
        self._mouse_down = False
        self._last_touch_pos = (0, 0)
        self._last_move_send_time = 0.0

        # Wheel event throttling — accumulate deltas and send at most every 50ms
        self._wheel_accum_h = 0.0
        self._wheel_accum_v = 0.0
        self._wheel_timer: Optional[QTimer] = None
        self._last_wheel_send_time = 0.0
        self._WHEEL_THROTTLE_MS = 50  # minimum ms between scroll sends

        # WASD Game Controls (Virtual Analog Stick)
        self.settings_manager: Optional[SettingsManager] = None
        self.game_mode_enabled: bool = False
        self.joystick_pos = [0.18, 0.72]       # [rel_x, rel_y] within video frame
        self.joystick_radius = 0.11           # normalized radius based on video height
        self.joystick_opacity: float = 0.65   # HUD overlay opacity (0.1 to 1.0)
        self.joystick_profile: str = "roblox" # Active game profile (default roblox)
        self.extra_keys_enabled: bool = True  # Show & inject mapped action keys
        self.button_radius_scale: float = 1.0 # Global scale for action buttons

        # Active keymapped action buttons list: [{"id": str, "key": str, "name": str, "x": float, "y": float, "radius": int}]
        self.active_buttons: List[Dict[str, Any]] = []
        self._key_to_button_map: Dict[int, Dict[str, Any]] = {}

        # On-Screen Keymapper Live Edit Mode
        self.keymapper_edit_mode: bool = False
        self._selected_button_idx: Optional[int] = None
        self._waiting_for_key_press: bool = False
        self._dragged_node: Optional[str] = None  # "wasd" or "btn_{idx}"
        self._banner_rect: Optional[QRect] = None
        self._btn_add_rect: Optional[QRect] = None
        self._btn_save_rect: Optional[QRect] = None
        self._btn_cancel_rect: Optional[QRect] = None
        self._del_button_rects: Dict[int, QRect] = {}

        self._pressed_wasd = set()
        self._pressed_action_keys = set()
        self._active_action_pointers = {}     # qt_key -> pointer_id
        self._joystick_active = False
        self._dragging_joystick = False
        self._last_joystick_coords = (0, 0)
        self._current_stick_vec = [0.0, 0.0]  # [dx, dy] current interpolated stick vector
        self._target_stick_vec = [0.0, 0.0]   # [dx, dy] target stick vector
        self._wasd_tick_count = 0
        self._joystick_font: Optional[QFont] = None

        if PYSIDE_AVAILABLE:
            self._wasd_timer = QTimer(self)
            self._wasd_timer.setInterval(25)  # 40 Hz smooth drag motion stream
            self._wasd_timer.timeout.connect(self._on_wasd_timer_tick)
        else:
            self._wasd_timer = None

        # Display Scale & Aspect Ratio Modes
        # 'fit': Preserves exact 1:1 hardware aspect ratio (Rasio Asli) - Default on launch
        # 'fill': Stretches/fills entire available widget geometry edge-to-edge
        self.scale_mode: str = "fit"
        self.fullscreen_mode: bool = False
        self.fullscreen_scale_mode: str = "fit"

        # Widget styling and attributes
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setStyleSheet("background-color: #090d16;")

    def set_device_dimensions(self, width: int, height: int):
        """Sets expected device resolution for aspect ratio calculation."""
        self._device_width = max(1, width)
        self._device_height = max(1, height)
        self.updateGeometry()

    def show_overlay(self, message: str):
        """Shows a dimmed status overlay so a stale frame never looks live."""
        self._overlay_message = message
        self.update()

    def show_connecting(self, title: str = "Beralih Device...", subtitle: str = ""):
        """Shows a connection status overlay during device switching."""
        msg = f"{title}\n{subtitle}" if subtitle else title
        self.show_overlay(msg)

    def show_disconnected(self, title: str = "Terputus", subtitle: str = ""):
        """Shows a disconnected overlay message."""
        msg = f"{title}\n{subtitle}" if subtitle else title
        self.show_overlay(msg)

    def clear_overlay(self):
        if self._overlay_message is not None:
            self._overlay_message = None
            self.update()

    def update_frame(self, frame: DecodedFrame):
        """
        Consumes a newly decoded frame, constructs QImage and triggers repaint.
        Calculates render latency and real frame rate.
        
        Potato-laptop optimization: only create new QImage if dimensions change.
        Invalidate the scaled pixmap cache so paintEvent rescales.
        """
        now = time.perf_counter()
        self._last_frame_time = now

        # A decoded frame proves the stream is live again; drop any leftover
        # disconnect banner so it can never cover a healthy session.
        self._overlay_message = None

        # Calculate actual video FPS with EMA smoothing to prevent 0.5s boundary jitter
        self._frame_count += 1
        fps_elapsed = now - self._last_fps_calc_time
        if fps_elapsed >= 0.5:
            inst_fps = self._frame_count / fps_elapsed
            if self._fps <= 0.1:
                self._fps = inst_fps
            else:
                self._fps = (0.30 * inst_fps) + (0.70 * self._fps)
            self._frame_count = 0
            self._last_fps_calc_time = now

        # Create QImage from buffer (prefer 32-bit RGBA8888 to avoid CPU 24->32-bit conversion during paint)
        img_format = (
            QImage.Format.Format_RGBA8888
            if frame.linesize >= frame.width * 4
            else QImage.Format.Format_RGB888
        )
        image = QImage(
            frame.data,
            frame.width,
            frame.height,
            frame.linesize,
            img_format,
        )

        self._current_image = image
        self._current_frame = frame

        # Detect dimension change (orientation swap from server-side encoder restart)
        if frame.width != self._device_width or frame.height != self._device_height:
            self._device_width = frame.width
            self._device_height = frame.height
            self.dimension_changed.emit(frame.width, frame.height)
        
        self._device_width = frame.width
        self._device_height = frame.height

        # Calculate latency from socket arrival to render trigger (EMA-smoothed for stability)
        latency_ms = max(0.0, (now - frame.receive_time) * 1000.0)
        self._last_latency_ms = latency_ms

        if not self._latency_samples:
            self._average_latency_ms = latency_ms
        else:
            self._average_latency_ms = (0.15 * latency_ms) + (0.85 * self._average_latency_ms)
        self._latency_samples.append(latency_ms)
        if len(self._latency_samples) > 30:
            self._latency_samples.pop(0)

        # Trigger immediate repaint for zero-latency presentation
        self.update()

    def paintEvent(self, event: QPaintEvent):
        """Paints the current frame with letterboxing and HUD overlay.
        
        Potato-laptop optimization:
        - Uses cached pre-scaled QPixmap when video rect hasn't changed
        - drawPixmap is much faster than drawImage with scaling
        - Disables all render hints for fastest painting
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        dest_rect = self.get_video_rect()
        w_rect = self.rect()

        # If no frame arrived in the last 0.5s, report 0 FPS (frozen or static)
        now = time.perf_counter()
        if now - self._last_frame_time > 2.0:
            self._fps = 0.0

        # Draw frame if available
        if self._current_image is not None and not self._current_image.isNull():
            # Only fill background (letterbox bars) if video doesn't cover entire widget
            if dest_rect != w_rect:
                bg_color = QColor("#090d16")
                if dest_rect.left() > 0:
                    painter.fillRect(QRect(0, 0, dest_rect.left(), w_rect.height()), bg_color)
                    painter.fillRect(QRect(dest_rect.right() + 1, 0, w_rect.width() - dest_rect.right() - 1, w_rect.height()), bg_color)
                if dest_rect.top() > 0:
                    painter.fillRect(QRect(0, 0, w_rect.width(), dest_rect.top()), bg_color)
                    painter.fillRect(QRect(0, dest_rect.bottom() + 1, w_rect.width(), w_rect.height() - dest_rect.bottom() - 1), bg_color)

            # Direct hardware-accelerated drawImage: zero allocations, no CPU pixmap re-scaling
            painter.drawImage(dest_rect, self._current_image)
        else:
            painter.fillRect(w_rect, QColor("#090d16"))
            painter.setPen(QColor("#8b949e"))
            font = QFont("Segoe UI", 12)
            painter.setFont(font)
            painter.drawText(
                w_rect,
                Qt.AlignmentFlag.AlignCenter,
                "Waiting for video stream...",
            )

        # Draw persistent HUD overlay cleanly on every rendered frame to prevent flicker
        if self.show_hud:
            self._paint_count += 1
            self._draw_hud(painter, dest_rect)

        if self._overlay_message:
            # Sleek frosted floating banner: keeps phone screen legible while reconnecting
            if self._overlay_font is None:
                self._overlay_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.fillRect(w_rect, QColor(13, 17, 23, 110))
            painter.setFont(self._overlay_font)
            metrics = painter.fontMetrics()
            text = metrics.elidedText(
                self._overlay_message,
                Qt.TextElideMode.ElideRight,
                max(80, w_rect.width() - 56),
            )
            banner_w = min(w_rect.width() - 24, metrics.horizontalAdvance(text) + 36)
            banner_h = metrics.height() + 16
            banner = QRect(
                (w_rect.width() - banner_w) // 2,
                14,
                banner_w,
                banner_h,
            )
            is_warning = any(w in self._overlay_message.lower() for w in ["lost", "stop", "disconnect", "error"])
            border_color = QColor("#f85149") if is_warning else QColor("#d29922")
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(QBrush(QColor(22, 27, 34, 235)))
            painter.setPen(QPen(border_color, 1))
            painter.drawRoundedRect(banner, 10, 10)
            painter.setPen(QColor("#f0f6fc"))
            painter.drawText(banner, Qt.AlignmentFlag.AlignCenter, text)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        if (self.game_mode_enabled or self.keymapper_edit_mode) and not self._overlay_message:
            self._draw_joystick_hud(painter, dest_rect)

        painter.end()

    def set_scale_mode(self, mode: str):
        """Sets scale mode: 'fit' (Rasio Asli) or 'fill' (Penuhi Layar)."""
        if mode in ("fit", "fill"):
            self.scale_mode = mode
            self.updateGeometry()
            self.update()

    def toggle_scale_mode(self) -> str:
        """Toggles between 'fit' (Rasio Asli) and 'fill' (Penuhi Layar)."""
        self.scale_mode = "fill" if self.scale_mode == "fit" else "fit"
        self.updateGeometry()
        self.update()
        return self.scale_mode

    def get_video_rect(self) -> QRect:
        """
        Calculates the QRect where the video is drawn based on current scale mode.
        - 'fit' (Rasio Asli): ALWAYS strictly preserves exact 1:1 hardware aspect ratio.
        - 'fill' (Penuhi): Stretches to fill full widget bounds (0, 0, w, h).
        """
        widget_w = self.width()
        widget_h = self.height()

        if self._device_width <= 0 or self._device_height <= 0 or widget_w <= 0 or widget_h <= 0:
            return QRect(0, 0, max(1, widget_w), max(1, widget_h))

        if self.scale_mode == "fill":
            return QRect(0, 0, widget_w, widget_h)

        # Standard 1:1 aspect-ratio preservation ('fit' / Rasio Asli)
        # Prefer actual decoded image dimensions so aspect ratio stays exact on any phone ratio
        if self._current_image is not None and not self._current_image.isNull() and self._current_image.height() > 0:
            aspect_ratio = self._current_image.width() / self._current_image.height()
        else:
            aspect_ratio = self._device_width / self._device_height
        widget_ratio = widget_w / widget_h

        if widget_ratio > aspect_ratio:
            # Widget is wider than video -> pillarboxed (black bars left/right)
            video_h = widget_h
            video_w = max(1, round(video_h * aspect_ratio))
            x = (widget_w - video_w) // 2
            y = 0
        else:
            # Widget is taller than video -> letterboxed (black bars top/bottom)
            video_w = widget_w
            video_h = max(1, round(video_w / aspect_ratio))
            x = 0
            y = (widget_h - video_h) // 2

        return QRect(x, y, max(1, video_w), max(1, video_h))

    def widget_to_device_coords(self, wx: int, wy: int) -> Optional[Tuple[int, int]]:
        """
        Translates widget coordinates (wx, wy) into device screen coordinates (dx, dy).
        Returns None if coordinates fall outside the active video rectangle.
        """
        video_rect = self.get_video_rect()
        if not video_rect.contains(wx, wy):
            return None

        # Offset within the video rectangle
        rel_x = wx - video_rect.left()
        rel_y = wy - video_rect.top()

        dev_x = int((rel_x / max(1, video_rect.width())) * self._device_width)
        dev_y = int((rel_y / max(1, video_rect.height())) * self._device_height)

        # Clamp to device boundaries
        dev_x = max(0, min(self._device_width - 1, dev_x))
        dev_y = max(0, min(self._device_height - 1, dev_y))

        return dev_x, dev_y

    def _draw_hud(self, painter: QPainter, video_rect: QRect):
        """Draws a sleek translucent HUD pill with performance metrics.
        Optimized: caches font object to avoid recreation every paint."""
        fps_text = f"{self._fps:.0f} FPS"
        latency_text = f"{self._average_latency_ms:.0f} ms"
        res_text = f"{self._device_width}x{self._device_height}"

        hud_text = f"{fps_text}  •  {latency_text}  •  {res_text}"

        painter.save()
        if self._hud_font is None:
            self._hud_font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        painter.setFont(self._hud_font)
        metrics = painter.fontMetrics()
        text_w = metrics.horizontalAdvance(hud_text)
        text_h = metrics.height()

        padding_x = 12
        padding_y = 6
        pill_w = text_w + padding_x * 2
        pill_h = text_h + padding_y * 2

        # Position HUD at top-right of widget with margin
        margin = 12
        pill_x = self.width() - pill_w - margin
        pill_y = margin

        # Pill background
        pill_rect = QRect(pill_x, pill_y, pill_w, pill_h)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.setBrush(QBrush(QColor(15, 20, 30, 200)))
        painter.drawRoundedRect(pill_rect, 8, 8)

        # Latency color indicator dot
        dot_color = QColor("#2ea043") if self._average_latency_ms < 60 else (
            QColor("#e3b341") if self._average_latency_ms < 100 else QColor("#f85149")
        )
        dot_x = pill_x + 8
        dot_y = pill_y + pill_h // 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(dot_color))
        painter.drawEllipse(QPoint(dot_x, dot_y), 3, 3)

        # HUD text
        painter.setPen(QColor("#f0f6fc"))
        text_x = pill_x + padding_x + 4
        text_y = pill_y + padding_y + metrics.ascent()
        painter.drawText(text_x, text_y, hud_text)

        painter.restore()

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def latency_ms(self) -> float:
        return self._average_latency_ms

    def set_game_mode(self, enabled: bool):
        """Enables or disables the WASD virtual game controller."""
        self.game_mode_enabled = enabled
        if not enabled:
            if self.keymapper_edit_mode:
                self.keymapper_edit_mode = False
                self.keymapper_mode_changed.emit(False)
            if getattr(self, "_wasd_timer", None) and self._wasd_timer.isActive():
                self._wasd_timer.stop()
            if self._joystick_active and self.control_manager:
                self.control_manager.handle_joystick_touch(
                    1, self._last_joystick_coords[0], self._last_joystick_coords[1],
                    self._device_width, self._device_height
                )
            self._joystick_active = False
            self._pressed_wasd.clear()
            self._current_stick_vec = [0.0, 0.0]
            self._target_stick_vec = [0.0, 0.0]
            self._pressed_action_keys.clear()
            self._active_action_pointers.clear()
        self.update()

    def update_game_settings(self, pos_x: float, pos_y: float, radius: float,
                             opacity: float, profile: str, extra_keys: bool,
                             button_scale: float = 1.0):
        """Updates live game controller configuration."""
        self.joystick_pos = [max(0.05, min(0.95, pos_x)), max(0.05, min(0.95, pos_y))]
        self.joystick_radius = max(0.04, min(0.25, radius))
        self.joystick_opacity = max(0.1, min(1.0, opacity))
        self.button_radius_scale = max(0.6, min(2.0, button_scale))
        self.extra_keys_enabled = extra_keys
        if profile != self.joystick_profile or not self.active_buttons:
            self.load_keymap_profile(profile)
        else:
            self.update()

    def load_keymap_profile(self, profile_name: str, settings_mgr: Optional[Any] = None):
        """Loads keymap configuration (WASD position & buttons) for given profile."""
        if settings_mgr is not None:
            self.settings_manager = settings_mgr
        self.joystick_profile = profile_name

        keymap = {}
        if self.settings_manager and hasattr(self.settings_manager, "get_keymap"):
            keymap = self.settings_manager.get_keymap(profile_name)
        if not keymap:
            keymap = DEFAULT_KEYMAPS.get(profile_name, DEFAULT_KEYMAPS.get("roblox", {}))

        if "wasd" in keymap:
            w = keymap["wasd"]
            self.joystick_pos = [float(w.get("x", 0.18)), float(w.get("y", 0.72))]
            self.joystick_radius = float(w.get("radius", 0.11))

        raw_buttons = keymap.get("buttons", [])
        self.active_buttons = [dict(b) for b in raw_buttons]
        self._update_button_map()
        self.update()

    def _update_button_map(self):
        """Re-indexes active buttons by Qt.Key code for sub-millisecond lookup during gameplay."""
        self._key_to_button_map.clear()
        for idx, btn in enumerate(self.active_buttons):
            k_code = key_name_to_qt(btn.get("key", ""))
            if k_code is not None:
                self._key_to_button_map[k_code] = {"button": btn, "index": idx}

    def toggle_keymapper_edit_mode(self, enabled: Optional[bool] = None) -> bool:
        """Toggles or sets the visual On-Screen Keymapper editor mode."""
        old_mode = self.keymapper_edit_mode
        if enabled is None:
            self.keymapper_edit_mode = not self.keymapper_edit_mode
        else:
            self.keymapper_edit_mode = bool(enabled)

        if self.keymapper_edit_mode:
            self.set_game_mode(True)
            self._selected_button_idx = None
            self._waiting_for_key_press = False
            self._dragged_node = None
            self.setFocus()
        else:
            # Auto-save changes when exiting edit mode
            if old_mode:
                self.save_current_keymap()
            self._selected_button_idx = None
            self._waiting_for_key_press = False
            self._dragged_node = None

        self.keymapper_mode_changed.emit(self.keymapper_edit_mode)
        self.update()
        return self.keymapper_edit_mode

    def save_current_keymap(self):
        """Saves current button layout and WASD coordinates to SettingsManager and disk."""
        keymap = {
            "name": self.joystick_profile.capitalize(),
            "wasd": {
                "x": round(self.joystick_pos[0], 3),
                "y": round(self.joystick_pos[1], 3),
                "radius": round(self.joystick_radius, 3)
            },
            "buttons": self.active_buttons
        }
        if self.settings_manager and hasattr(self.settings_manager, "save_keymap"):
            self.settings_manager.save_keymap(self.joystick_profile, keymap)
            s = self.settings_manager.current
            s.joystick_profile = self.joystick_profile
            s.joystick_x = self.joystick_pos[0]
            s.joystick_y = self.joystick_pos[1]
            s.joystick_radius = self.joystick_radius
            s.joystick_opacity = self.joystick_opacity
            s.button_radius_scale = self.button_radius_scale
            s.game_mode = self.game_mode_enabled
            if hasattr(self.settings_manager, "save"):
                self.settings_manager.save()
        self.keymap_saved.emit(self.joystick_profile, keymap)

    def _update_wasd_joystick(self):
        """
        Updates WASD directional state and starts or stops emulator-grade analog drag.
        On initial keypress, injects ACTION_DOWN at the center followed by immediate
        intermediate drag steps toward the perimeter to emulate a natural thumb swipe
        (preventing Android and game engines from registering a tap/click).
        Maintains an active ~40Hz motion stream while keys remain held.
        """
        dx, dy = 0.0, 0.0
        if Qt.Key.Key_W in self._pressed_wasd:
            dy -= 1.0
        if Qt.Key.Key_S in self._pressed_wasd:
            dy += 1.0
        if Qt.Key.Key_A in self._pressed_wasd:
            dx -= 1.0
        if Qt.Key.Key_D in self._pressed_wasd:
            dx += 1.0

        if dx != 0.0 and dy != 0.0:
            inv_len = 1.0 / math.hypot(dx, dy)
            dx *= inv_len
            dy *= inv_len

        self._target_stick_vec = [dx, dy]

        dev_cx = int(self.joystick_pos[0] * self._device_width)
        dev_cy = int(self.joystick_pos[1] * self._device_height)
        dev_radius = int(self.joystick_radius * self._device_height)

        if dx == 0.0 and dy == 0.0:
            # All WASD keys released -> stop timer and cleanly lift pointer
            if getattr(self, "_wasd_timer", None) and self._wasd_timer.isActive():
                self._wasd_timer.stop()

            if self._joystick_active:
                self._joystick_active = False
                if self.control_manager:
                    self.control_manager.handle_joystick_touch(
                        1,  # ACTION_UP
                        self._last_joystick_coords[0], self._last_joystick_coords[1],
                        self._device_width, self._device_height
                    )
            self._current_stick_vec = [0.0, 0.0]
        else:
            # WASD key pressed or direction updated
            if not self._joystick_active:
                # 1. Initial contact: DOWN at center of joystick
                self._joystick_active = True
                self._current_stick_vec = [dx * 0.4, dy * 0.4]
                if self.control_manager:
                    self.control_manager.handle_joystick_touch(
                        0,  # ACTION_DOWN at center
                        dev_cx, dev_cy,
                        self._device_width, self._device_height
                    )
                    # 2. Authentic thumb drag progression: 2 rapid intermediate drag frames
                    # crossing the deadzone/touch-slop boundary so the game engine registers
                    # a continuous swipe/drag rather than a stationary tap or click
                    step1_x = max(0, min(self._device_width - 1, int(dev_cx + dx * dev_radius * 0.4)))
                    step1_y = max(0, min(self._device_height - 1, int(dev_cy + dy * dev_radius * 0.4)))
                    self.control_manager.handle_joystick_touch(
                        2,  # ACTION_MOVE
                        step1_x, step1_y,
                        self._device_width, self._device_height
                    )
                    step2_x = max(0, min(self._device_width - 1, int(dev_cx + dx * dev_radius * 0.75)))
                    step2_y = max(0, min(self._device_height - 1, int(dev_cy + dy * dev_radius * 0.75)))
                    self.control_manager.handle_joystick_touch(
                        2,  # ACTION_MOVE
                        step2_x, step2_y,
                        self._device_width, self._device_height
                    )

            # Start continuous drag timer if not running
            if getattr(self, "_wasd_timer", None) and not self._wasd_timer.isActive():
                self._wasd_timer.start(25)

            # Fire immediate tick to update position and send fresh ACTION_MOVE
            self._on_wasd_timer_tick()

        self.update()

    def _on_wasd_timer_tick(self):
        """
        Pumps continuous analog drag MotionEvents while WASD is held (~40 Hz).
        Smoothly interpolates stick direction with zero coordinate jitter or dithering,
        giving rock-solid, emulator-grade stability in 3D and 2D games.
        """
        if not self._joystick_active or not self._pressed_wasd:
            if getattr(self, "_wasd_timer", None) and self._wasd_timer.isActive():
                self._wasd_timer.stop()
            return

        dev_cx = int(self.joystick_pos[0] * self._device_width)
        dev_cy = int(self.joystick_pos[1] * self._device_height)
        dev_radius = int(self.joystick_radius * self._device_height)

        # Smooth directional interpolation towards target vector
        diff_x = self._target_stick_vec[0] - self._current_stick_vec[0]
        diff_y = self._target_stick_vec[1] - self._current_stick_vec[1]
        dist = math.hypot(diff_x, diff_y)

        if dist < 0.05:
            self._current_stick_vec[0] = self._target_stick_vec[0]
            self._current_stick_vec[1] = self._target_stick_vec[1]
        else:
            alpha = 0.70
            self._current_stick_vec[0] += diff_x * alpha
            self._current_stick_vec[1] += diff_y * alpha

        cur_x = self._current_stick_vec[0]
        cur_y = self._current_stick_vec[1]

        # Target coordinates: rounded directly without any micro-dither to avoid vibrating/shaking in games
        target_x = max(0, min(self._device_width - 1, int(round(dev_cx + cur_x * dev_radius))))
        target_y = max(0, min(self._device_height - 1, int(round(dev_cy + cur_y * dev_radius))))
        self._last_joystick_coords = (target_x, target_y)

        if self.control_manager:
            self.control_manager.handle_joystick_touch(
                2,  # ACTION_MOVE
                target_x, target_y,
                self._device_width, self._device_height
            )

        self.update()

    def _draw_joystick_hud(self, painter: QPainter, v_rect: QRect):
        """Renders either the live game HUD or the On-Screen Keymapper visual editor."""
        is_edit = self.keymapper_edit_mode
        opacity = 0.90 if is_edit else max(0.1, min(1.0, getattr(self, "joystick_opacity", 0.65)))
        cx = v_rect.left() + int(self.joystick_pos[0] * v_rect.width())
        cy = v_rect.top() + int(self.joystick_pos[1] * v_rect.height())
        r = max(28, int(self.joystick_radius * v_rect.height()))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # -------------------------------------------------------------
        # 1. Edit Mode Tint and Top Control Banner
        # -------------------------------------------------------------
        if is_edit:
            # Semi-transparent dark tint so video remains visible beneath
            painter.fillRect(v_rect, QColor(0, 0, 0, 75))

            # Top Editor Banner
            banner_w = min(v_rect.width() - 20, 780)
            banner_h = 38
            bx = v_rect.left() + (v_rect.width() - banner_w) // 2
            by = v_rect.top() + 10
            self._banner_rect = QRect(bx, by, banner_w, banner_h)

            painter.setBrush(QBrush(QColor(11, 16, 29, 245)))
            painter.setPen(QPen(QColor(0, 210, 255, 180), 1.5))
            painter.drawRoundedRect(self._banner_rect, 8, 8)

            banner_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            painter.setFont(banner_font)
            painter.setPen(QColor(241, 245, 249))
            title_text = f"🎯 ATUR TOMBOL DI LAYAR  [{self.joystick_profile.upper()}] • Geser langsung ke tombol game"
            painter.drawText(QRect(bx + 14, by, banner_w - 290, banner_h),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title_text)

            # Banner Action Buttons: [+ Tambah] [✔ Simpan] [✕ Batal]
            btn_y = by + 5
            btn_h = 28

            # [+ Tambah Tombol]
            self._btn_add_rect = QRect(bx + banner_w - 270, btn_y, 82, btn_h)
            painter.setBrush(QBrush(QColor(19, 27, 46, 240)))
            painter.setPen(QPen(QColor(0, 242, 155, 180), 1))
            painter.drawRoundedRect(self._btn_add_rect, 5, 5)
            painter.setPen(QColor(0, 242, 155))
            painter.drawText(self._btn_add_rect, Qt.AlignmentFlag.AlignCenter, "+ Tambah")

            # [✔ Simpan]
            self._btn_save_rect = QRect(bx + banner_w - 180, btn_y, 90, btn_h)
            painter.setBrush(QBrush(QColor(16, 185, 129, 240)))
            painter.setPen(QPen(QColor(255, 255, 255, 180), 1))
            painter.drawRoundedRect(self._btn_save_rect, 5, 5)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(self._btn_save_rect, Qt.AlignmentFlag.AlignCenter, "✔ Simpan")

            # [✕ Batal]
            self._btn_cancel_rect = QRect(bx + banner_w - 82, btn_y, 70, btn_h)
            painter.setBrush(QBrush(QColor(30, 41, 59, 240)))
            painter.setPen(QPen(QColor(148, 163, 184, 150), 1))
            painter.drawRoundedRect(self._btn_cancel_rect, 5, 5)
            painter.setPen(QColor(203, 213, 225))
            painter.drawText(self._btn_cancel_rect, Qt.AlignmentFlag.AlignCenter, "✕ Batal")

        # -------------------------------------------------------------
        # 2. WASD Analog Stick HUD
        # -------------------------------------------------------------
        base_alpha = int(140 * opacity)
        painter.setBrush(QBrush(QColor(9, 13, 22, base_alpha)))
        if is_edit:
            border_col = QColor(0, 242, 155) if self._dragged_node == "wasd" else QColor(0, 210, 255)
            painter.setPen(QPen(border_col, 2.5, Qt.PenStyle.DashLine if self._dragged_node == "wasd" else Qt.PenStyle.SolidLine))
        else:
            border_alpha = int(220 * opacity)
            border_col = QColor(0, 210, 255, border_alpha) if self._joystick_active else QColor(100, 150, 240, int(120 * opacity))
            painter.setPen(QPen(border_col, 2.0 if not self._joystick_active else 2.5))

        painter.drawEllipse(QPoint(cx, cy), r, r)

        # Crosshairs
        painter.setPen(QPen(QColor(255, 255, 255, int(40 * opacity)), 1))
        painter.drawLine(cx - r + 8, cy, cx + r - 8, cy)
        painter.drawLine(cx, cy - r + 8, cx, cy + r - 8)

        # WASD Key indicators
        if self._joystick_font is None:
            self._joystick_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(self._joystick_font)
        fm = painter.fontMetrics()

        keys_info = [
            ("W", Qt.Key.Key_W, cx, cy - r + 14),
            ("S", Qt.Key.Key_S, cx, cy + r - 14),
            ("A", Qt.Key.Key_A, cx - r + 14, cy),
            ("D", Qt.Key.Key_D, cx + r - 14, cy),
        ]

        for label, k_enum, kx, ky in keys_info:
            is_active = k_enum in self._pressed_wasd
            if is_active:
                painter.setBrush(QBrush(QColor(0, 242, 155, int(230 * opacity))))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPoint(kx, ky), 10, 10)
                painter.setPen(QColor(255, 255, 255, int(255 * opacity)))
            else:
                painter.setPen(QColor(200, 210, 225, int(180 * opacity)))
            tw = fm.horizontalAdvance(label)
            th = fm.ascent() // 2
            painter.drawText(kx - tw // 2, ky + th, label)

        # Knob
        knob_r = int(r * 0.38)
        knob_x = cx + int(self._current_stick_vec[0] * r * 0.70)
        knob_y = cy + int(self._current_stick_vec[1] * r * 0.70)
        knob_fill = QColor(0, 210, 255, int(200 * opacity)) if self._joystick_active else QColor(19, 27, 46, int(180 * opacity))
        painter.setBrush(QBrush(knob_fill))
        painter.setPen(QPen(QColor(255, 255, 255, int(240 * opacity)) if self._joystick_active else QColor(0, 210, 255, int(160 * opacity)), 2))
        painter.drawEllipse(QPoint(knob_x, knob_y), knob_r, knob_r)

        if is_edit:
            label_pill = QRect(cx - 55, cy + r + 6, 110, 18)
            painter.setBrush(QBrush(QColor(11, 16, 29, 220)))
            painter.setPen(QPen(QColor(0, 210, 255, 140), 1))
            painter.drawRoundedRect(label_pill, 4, 4)
            painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            painter.setPen(QColor(0, 210, 255))
            painter.drawText(label_pill, Qt.AlignmentFlag.AlignCenter, "WASD (Geser)")

        # -------------------------------------------------------------
        # 3. Action Keys HUD & Custom Buttons
        # -------------------------------------------------------------
        self._del_button_rects.clear()
        if getattr(self, "extra_keys_enabled", True) or is_edit:
            action_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            painter.setFont(action_font)

            for idx, btn in enumerate(self.active_buttons):
                kx = v_rect.left() + int(btn.get("x", 0.5) * v_rect.width())
                ky = v_rect.top() + int(btn.get("y", 0.5) * v_rect.height())
                base_r = btn.get("radius", 22)
                kr = max(16, int(base_r * self.button_radius_scale))

                k_str = btn.get("key", "?")
                k_code = key_name_to_qt(k_str)
                is_pressed = (k_code is not None) and (k_code in self._pressed_action_keys)
                is_selected = is_edit and (self._selected_button_idx == idx)

                if is_edit:
                    if is_selected:
                        painter.setBrush(QBrush(QColor(0, 242, 155, 160)))
                        painter.setPen(QPen(QColor(255, 255, 255), 2.5))
                        painter.drawEllipse(QPoint(kx, ky), kr + 4, kr + 4)
                    else:
                        painter.setBrush(QBrush(QColor(14, 21, 38, 200)))
                        painter.setPen(QPen(QColor(0, 210, 255, 220), 2))
                        painter.drawEllipse(QPoint(kx, ky), kr, kr)

                    # Delete button (✕) pill at top-right
                    del_x = kx + int(kr * 0.70) - 7
                    del_y = ky - int(kr * 0.70) - 7
                    del_rect = QRect(del_x, del_y, 16, 16)
                    self._del_button_rects[idx] = del_rect

                    painter.setBrush(QBrush(QColor(239, 68, 68, 230)))
                    painter.setPen(QPen(QColor(255, 255, 255, 200), 1))
                    painter.drawEllipse(del_rect)
                    painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                    painter.setPen(QColor(255, 255, 255))
                    painter.drawText(del_rect, Qt.AlignmentFlag.AlignCenter, "✕")
                    painter.setFont(action_font)

                    # Button label
                    display_text = "Tekan..." if (is_selected and self._waiting_for_key_press) else k_str
                    painter.setPen(QColor(255, 255, 255) if not is_selected else QColor(9, 13, 22))
                    painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, display_text)

                else:
                    # Normal gameplay rendering
                    if is_pressed:
                        painter.setBrush(QBrush(QColor(0, 242, 155, int(230 * opacity))))
                        painter.setPen(QPen(QColor(255, 255, 255, int(255 * opacity)), 2))
                        painter.drawEllipse(QPoint(kx, ky), kr + 2, kr + 2)
                        painter.setPen(QColor(9, 13, 22, int(255 * opacity)))
                        painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, k_str)
                    else:
                        painter.setBrush(QBrush(QColor(14, 21, 38, int(160 * opacity))))
                        painter.setPen(QPen(QColor(0, 210, 255, int(150 * opacity)), 1.5))
                        painter.drawEllipse(QPoint(kx, ky), kr, kr)
                        painter.setPen(QColor(241, 245, 249, int(230 * opacity)))
                        painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, k_str)

        # -------------------------------------------------------------
        # 4. Helper Footer or Status Badge
        # -------------------------------------------------------------
        if is_edit:
            help_w = min(v_rect.width() - 24, 680)
            help_h = 24
            help_rect = QRect(v_rect.left() + (v_rect.width() - help_w) // 2, v_rect.bottom() - help_h - 10, help_w, help_h)
            painter.setBrush(QBrush(QColor(9, 13, 22, 220)))
            painter.setPen(QPen(QColor(0, 242, 155, 120), 1))
            painter.drawRoundedRect(help_rect, 6, 6)
            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor(0, 242, 155))
            painter.drawText(help_rect, Qt.AlignmentFlag.AlignCenter,
                             "💡 Klik tombol lalu tekan keyboard untuk ubah key  •  Klik ✕ atau tekan Delete untuk hapus  •  Enter untuk simpan")
        else:
            badge_rect = QRect(v_rect.left() + 12, v_rect.top() + 12, 270, 22)
            painter.setBrush(QBrush(QColor(9, 13, 22, int(180 * opacity))))
            painter.setPen(QPen(QColor(0, 242, 155, int(150 * opacity)), 1))
            painter.drawRoundedRect(badge_rect, 5, 5)
            painter.setPen(QColor(0, 242, 155, int(230 * opacity)))
            badge_font = QFont("Segoe UI", 8)
            painter.setFont(badge_font)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"🎮 Game Mode [{self.joystick_profile.upper()}] • WASD & Keymapper")

        painter.restore()

    # -------------------------------------------------------------------------
    # Mouse & Keyboard Event Overrides
    # -------------------------------------------------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        # Forward event to parent window if parent implements dropEvent
        parent_w = self.window()
        if parent_w and hasattr(parent_w, "dropEvent"):
            parent_w.dropEvent(event)
        else:
            event.ignore()

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, 'position') else event.pos()
        px, py = int(pos.x()), int(pos.y())
        v_rect = self.get_video_rect()

        # 1. On-Screen Keymapper Editor Handling
        if self.keymapper_edit_mode:
            # Banner button checks
            if self._btn_save_rect and self._btn_save_rect.contains(px, py):
                self.save_current_keymap()
                self.toggle_keymapper_edit_mode(False)
                event.accept()
                return

            if self._btn_cancel_rect and self._btn_cancel_rect.contains(px, py):
                self.load_keymap_profile(self.joystick_profile)
                self.toggle_keymapper_edit_mode(False)
                event.accept()
                return

            if self._btn_add_rect and self._btn_add_rect.contains(px, py):
                new_btn = {
                    "id": f"btn_{len(self.active_buttons) + 1}",
                    "key": "?",
                    "name": "",
                    "x": 0.5,
                    "y": 0.5,
                    "radius": 22
                }
                self.active_buttons.append(new_btn)
                self._selected_button_idx = len(self.active_buttons) - 1
                self._waiting_for_key_press = True
                self._dragged_node = f"btn_{self._selected_button_idx}"
                self._update_button_map()
                self.update()
                event.accept()
                return

            # Delete pill checks (✕)
            for idx, d_rect in list(self._del_button_rects.items()):
                if d_rect.contains(px, py):
                    if 0 <= idx < len(self.active_buttons):
                        self.active_buttons.pop(idx)
                        self._selected_button_idx = None
                        self._waiting_for_key_press = False
                        self._update_button_map()
                        self.save_current_keymap()
                        self.update()
                        event.accept()
                        return

            # Check WASD circle drag hit
            cx = v_rect.left() + int(self.joystick_pos[0] * v_rect.width())
            cy = v_rect.top() + int(self.joystick_pos[1] * v_rect.height())
            r = max(28, int(self.joystick_radius * v_rect.height()))
            if math.hypot(px - cx, py - cy) <= r * 1.15:
                self._dragged_node = "wasd"
                self._selected_button_idx = None
                self._waiting_for_key_press = False
                self.update()
                event.accept()
                return

            # Check action button hit
            for idx, btn in enumerate(self.active_buttons):
                bx = v_rect.left() + int(btn.get("x", 0.5) * v_rect.width())
                by = v_rect.top() + int(btn.get("y", 0.5) * v_rect.height())
                kr = max(16, int(btn.get("radius", 22) * self.button_radius_scale))
                if math.hypot(px - bx, py - by) <= kr * 1.15:
                    self._dragged_node = f"btn_{idx}"
                    self._selected_button_idx = idx
                    self._waiting_for_key_press = False
                    self.update()
                    event.accept()
                    return

            # If clicked on empty video space: Create a new button at that spot!
            if v_rect.contains(px, py):
                rx = (px - v_rect.left()) / max(1, v_rect.width())
                ry = (py - v_rect.top()) / max(1, v_rect.height())
                new_btn = {
                    "id": f"btn_{len(self.active_buttons) + 1}",
                    "key": "?",
                    "name": "",
                    "x": max(0.04, min(0.96, rx)),
                    "y": max(0.04, min(0.96, ry)),
                    "radius": 22
                }
                self.active_buttons.append(new_btn)
                self._selected_button_idx = len(self.active_buttons) - 1
                self._waiting_for_key_press = True
                self._dragged_node = f"btn_{self._selected_button_idx}"
                self._update_button_map()
                self.save_current_keymap()
                self.update()
                event.accept()
                return

        # 2. Normal Game Mode / Mouse Touch Handling
        coords = self.widget_to_device_coords(px, py)
        if coords:
            self._last_touch_pos = coords
            self._last_move_send_time = time.perf_counter()
            self._mouse_down = (event.button() == Qt.MouseButton.LeftButton)
            if self.control_manager:
                button_val = 1 if event.button() == Qt.MouseButton.LeftButton else (
                    2 if event.button() == Qt.MouseButton.RightButton else (
                        4 if event.button() == Qt.MouseButton.MiddleButton else 1
                    )
                )
                ctrl_down = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self.control_manager.handle_mouse_press(
                    coords[0], coords[1], self._device_width, self._device_height,
                    button=button_val, is_ctrl_pressed=ctrl_down
                )
        event.accept()

    def mouseDoubleClickEvent(self, event):
        """Forwards the second click of a double-click directly to mousePressEvent so 2 clicks always register as 2 clicks on Android."""
        self.mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, 'position') else event.pos()
        px, py = int(pos.x()), int(pos.y())
        v_rect = self.get_video_rect()

        # 1. On-Screen Keymapper dragging
        if self.keymapper_edit_mode and self._dragged_node and v_rect.width() > 0 and v_rect.height() > 0:
            rx = (px - v_rect.left()) / max(1, v_rect.width())
            ry = (py - v_rect.top()) / max(1, v_rect.height())
            if self._dragged_node == "wasd":
                self.joystick_pos[0] = max(0.06, min(0.94, rx))
                self.joystick_pos[1] = max(0.06, min(0.94, ry))
            elif self._dragged_node.startswith("btn_"):
                try:
                    b_idx = int(self._dragged_node.split("_")[1])
                    if 0 <= b_idx < len(self.active_buttons):
                        self.active_buttons[b_idx]["x"] = max(0.04, min(0.96, rx))
                        self.active_buttons[b_idx]["y"] = max(0.04, min(0.96, ry))
                except Exception:
                    pass
            self.update()
            event.accept()
            return

        # 2. Normal touch dragging
        if self._mouse_down:
            coords = self.widget_to_device_coords(px, py)
            if not coords:
                rel_x = max(0, min(v_rect.width(), px - v_rect.left()))
                rel_y = max(0, min(v_rect.height(), py - v_rect.top()))
                dx = int((rel_x / max(1, v_rect.width())) * self._device_width)
                dy = int((rel_y / max(1, v_rect.height())) * self._device_height)
                coords = (max(0, min(self._device_width - 1, dx)),
                          max(0, min(self._device_height - 1, dy)))

            now = time.perf_counter()
            if coords != self._last_touch_pos and (now - self._last_move_send_time) >= 0.016:
                self._last_move_send_time = now
                self._last_touch_pos = coords
                if self.control_manager:
                    self.control_manager.handle_mouse_move(
                        coords[0], coords[1], self._device_width, self._device_height, buttons=1
                    )
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.keymapper_edit_mode:
            was_dragging = bool(self._dragged_node)
            self._dragged_node = None
            if was_dragging:
                self.save_current_keymap()
            self.update()
            event.accept()
            return

        if self._mouse_down:
            self._mouse_down = False
            pos = event.position() if hasattr(event, 'position') else event.pos()
            coords = self.widget_to_device_coords(int(pos.x()), int(pos.y())) or self._last_touch_pos
            self._last_touch_pos = coords
            if self.control_manager:
                button_val = 1 if event.button() == Qt.MouseButton.LeftButton else (
                    2 if event.button() == Qt.MouseButton.RightButton else (
                        4 if event.button() == Qt.MouseButton.MiddleButton else 1
                    )
                )
                self.control_manager.handle_mouse_release(
                    coords[0], coords[1], self._device_width, self._device_height, button=button_val
                )
        event.accept()

    def wheelEvent(self, event):
        """Accumulates scroll deltas and sends at most every _WHEEL_THROTTLE_MS."""
        pos = event.position() if hasattr(event, 'position') else event.pos()
        coords = self.widget_to_device_coords(int(pos.x()), int(pos.y())) or self._last_touch_pos
        self._last_touch_pos = coords
        self._wheel_accum_h += event.angleDelta().x() / 120.0
        self._wheel_accum_v += event.angleDelta().y() / 120.0

        now = time.perf_counter()
        elapsed_ms = (now - self._last_wheel_send_time) * 1000.0

        if elapsed_ms >= self._WHEEL_THROTTLE_MS:
            self._flush_wheel()
        else:
            if self._wheel_timer is None:
                self._wheel_timer = QTimer(self)
                self._wheel_timer.setSingleShot(True)
                self._wheel_timer.timeout.connect(self._flush_wheel)
            if not self._wheel_timer.isActive():
                remaining = max(1, int(self._WHEEL_THROTTLE_MS - elapsed_ms))
                self._wheel_timer.start(remaining)
        event.accept()

    def _flush_wheel(self):
        """Sends the accumulated scroll deltas and resets accumulators."""
        h, v = self._wheel_accum_h, self._wheel_accum_v
        self._wheel_accum_h = 0.0
        self._wheel_accum_v = 0.0
        if (h == 0.0 and v == 0.0) or not self.control_manager:
            return
        self._last_wheel_send_time = time.perf_counter()

        tx, ty = self._last_touch_pos
        if tx <= 5 or ty <= 5 or tx >= self._device_width - 5 or ty >= self._device_height - 5:
            tx = self._device_width // 2
            ty = self._device_height // 2

        self.control_manager.handle_wheel(
            tx, ty,
            self._device_width, self._device_height,
            h_scroll=h, v_scroll=v
        )

    def _is_system_key_pressed(self, event=None) -> bool:
        """
        Detects whether Windows key (Meta) or critical OS shortcut modifiers are active.
        Prevents interference with Windows OS shortcuts like Win+Shift+S (Snipping Tool),
        Win+D, Win+E, Alt+Tab, etc., stopping spurious touch/key events from reaching Android.
        """
        if event is not None and PYSIDE_AVAILABLE:
            try:
                mods = event.modifiers()
                if bool(mods & Qt.KeyboardModifier.MetaModifier):
                    return True
                # Standalone Meta / Super key
                if event.key() in (Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R):
                    return True
            except Exception:
                pass

        if sys.platform == "win32":
            try:
                import ctypes
                u32 = ctypes.windll.user32
                # VK_LWIN = 0x5B, VK_RWIN = 0x5C
                if (u32.GetAsyncKeyState(0x5B) & 0x8000) or (u32.GetAsyncKeyState(0x5C) & 0x8000):
                    return True
            except Exception:
                pass
        return False

    def _release_all_touches_and_keys(self):
        """
        Releases all active multi-touch pointers, WASD virtual joystick,
        and mouse presses on Android when focus is lost or system hotkeys fire.
        Guarantees zero stuck touches or phantom volume/sprint button presses on phone.
        """
        sender = self.control_manager.sender if (self.control_manager and self.control_manager.sender) else None

        # 1. Release WASD virtual joystick
        if getattr(self, "_joystick_active", False) or self._pressed_wasd:
            self._pressed_wasd.clear()
            self._update_wasd_joystick()

        # 2. Release all active keymapped action buttons (pointers 2..15)
        if self._active_action_pointers:
            for k, pid in list(self._active_action_pointers.items()):
                entry = self._key_to_button_map.get(k)
                btn = entry["button"] if entry else None
                dev_x = int(btn["x"] * self._device_width) if btn else (self._device_width // 2)
                dev_y = int(btn["y"] * self._device_height) if btn else (self._device_height // 2)
                if sender:
                    try:
                        sender.inject_touch(
                            1,  # ACTION_UP
                            pid,
                            dev_x, dev_y,
                            self._device_width, self._device_height,
                            pressure=0, buttons=0
                        )
                    except Exception:
                        pass
            self._active_action_pointers.clear()
            self._pressed_action_keys.clear()

        # 3. Release mouse touch (pointer ID 0) if held
        if getattr(self, "_mouse_down", False):
            self._mouse_down = False
            tx, ty = getattr(self, "_last_touch_pos", (self._device_width // 2, self._device_height // 2))
            if sender:
                try:
                    sender.inject_touch(
                        1, 0, tx, ty,
                        self._device_width, self._device_height,
                        pressure=0, buttons=0
                    )
                except Exception:
                    pass

        self.update()

    def focusOutEvent(self, event):
        self._release_all_touches_and_keys()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        # 0. Windows System Hotkey Protection (e.g. Win+Shift+S Snipping Tool)
        if self._is_system_key_pressed(event):
            self._release_all_touches_and_keys()
            event.ignore()
            return

        # 0b. Fullscreen hotkey (F11) or Escape to exit Fullscreen
        if event.key() == Qt.Key.Key_F11:
            self.fullscreen_toggle_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and getattr(self, "fullscreen_mode", False) and not self.keymapper_edit_mode:
            self.fullscreen_toggle_requested.emit()
            event.accept()
            return

        # 1. On-Screen Keymapper Edit Mode
        if self.keymapper_edit_mode:
            if event.key() == Qt.Key.Key_Escape:
                self.toggle_keymapper_edit_mode(False)
                event.accept()
                return

            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.save_current_keymap()
                self.toggle_keymapper_edit_mode(False)
                event.accept()
                return

            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if self._selected_button_idx is not None and 0 <= self._selected_button_idx < len(self.active_buttons):
                    self.active_buttons.pop(self._selected_button_idx)
                    self._selected_button_idx = None
                    self._waiting_for_key_press = False
                    self._update_button_map()
                    self.save_current_keymap()
                    self.update()
                    event.accept()
                    return

            if self._selected_button_idx is not None and 0 <= self._selected_button_idx < len(self.active_buttons):
                kname = qt_to_key_name(event.key())
                if kname:
                    self.active_buttons[self._selected_button_idx]["key"] = kname
                    self.active_buttons[self._selected_button_idx]["name"] = kname
                    self._waiting_for_key_press = False
                    self._update_button_map()
                    self.save_current_keymap()
                    self.update()
                    event.accept()
                    return

        # 2. Normal Game Mode WASD & Keymapped Action Buttons
        if self.game_mode_enabled and not self.keymapper_edit_mode:
            # Directional WASD analog movement
            if event.key() in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
                if not event.isAutoRepeat():
                    self._pressed_wasd.add(event.key())
                    self._update_wasd_joystick()
                event.accept()
                return

            # Action button multi-touch injection
            if getattr(self, "extra_keys_enabled", True) and (event.key() in self._key_to_button_map):
                if not event.isAutoRepeat():
                    entry = self._key_to_button_map[event.key()]
                    btn = entry["button"]
                    idx = entry["index"]
                    self._pressed_action_keys.add(event.key())

                    # Assign unique non-colliding pointer ID per simultaneously active key
                    used_pids = set(self._active_action_pointers.values())
                    pid = next((p for p in range(2, 32) if p not in used_pids), 2 + (idx % 14))
                    self._active_action_pointers[event.key()] = pid
                    dev_x = int(btn["x"] * self._device_width)
                    dev_y = int(btn["y"] * self._device_height)

                    if self.control_manager and self.control_manager.sender:
                        try:
                            self.control_manager.sender.inject_touch(
                                0, # ACTION_DOWN
                                pid,
                                dev_x, dev_y,
                                self._device_width, self._device_height,
                                pressure=0xFFFF, buttons=1
                            )
                        except Exception:
                            pass
                    self.update()
                    event.accept()
                    return

        # 3. Default text / keyboard event forwarding to Android
        if self.control_manager:
            qt_key = event.key()
            text = event.text()
            modifiers = int(event.modifiers().value)
            self.control_manager.handle_key_press(qt_key, text, modifiers)
        event.accept()

    def keyReleaseEvent(self, event):
        if self._is_system_key_pressed(event):
            self._release_all_touches_and_keys()
            event.ignore()
            return

        if self.game_mode_enabled and not self.keymapper_edit_mode:
            if event.key() in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
                if not event.isAutoRepeat():
                    self._pressed_wasd.discard(event.key())
                    self._update_wasd_joystick()
                event.accept()
                return

            if getattr(self, "extra_keys_enabled", True) and (event.key() in self._key_to_button_map):
                if not event.isAutoRepeat():
                    entry = self._key_to_button_map[event.key()]
                    btn = entry["button"]
                    self._pressed_action_keys.discard(event.key())
                    pid = self._active_action_pointers.pop(event.key(), 2)
                    dev_x = int(btn["x"] * self._device_width)
                    dev_y = int(btn["y"] * self._device_height)

                    if self.control_manager and self.control_manager.sender:
                        try:
                            self.control_manager.sender.inject_touch(
                                1, # ACTION_UP
                                pid,
                                dev_x, dev_y,
                                self._device_width, self._device_height,
                                pressure=0, buttons=0
                            )
                        except Exception:
                            pass
                    self.update()
                    event.accept()
                    return

        super().keyReleaseEvent(event)
