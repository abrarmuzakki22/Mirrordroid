# client/ui/video_widget.py
# High-performance video rendering widget for MirrorDroid.
# Renders decoded frames with aspect-ratio preservation (letterboxing),
# tracks FPS and end-to-end latency, and calculates touch/mouse coordinates.
# Optimized for low-CPU (potato laptop) operation.

import math
import time
from typing import Optional, Tuple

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
    class _QtKeyFallback:
        def __getattr__(self, name):
            return name
    class Qt:
        Key = _QtKeyFallback()

from client.decoder import DecodedFrame

GAME_PROFILES = {
    "rpg": {
        "name": "Action RPG (Honkai: Star Rail / Genshin)",
        "keys": {
            Qt.Key.Key_Space: {"name": "Space", "sub": "Jump / Dodge", "x": 0.88, "y": 0.80, "radius": 28},
            Qt.Key.Key_Shift: {"name": "Shift", "sub": "Sprint / Dash", "x": 0.82, "y": 0.88, "radius": 22},
            Qt.Key.Key_Q:     {"name": "Q",     "sub": "Skill 1",       "x": 0.77, "y": 0.73, "radius": 22},
            Qt.Key.Key_E:     {"name": "E",     "sub": "Skill 2",       "x": 0.85, "y": 0.63, "radius": 22},
            Qt.Key.Key_F:     {"name": "F",     "sub": "Interact",      "x": 0.73, "y": 0.58, "radius": 20},
        }
    },
    "fps": {
        "name": "Battle Royale / FPS (PUBG Mobile)",
        "keys": {
            Qt.Key.Key_Space: {"name": "Space", "sub": "Jump",   "x": 0.89, "y": 0.78, "radius": 28},
            Qt.Key.Key_Shift: {"name": "Shift", "sub": "Sprint", "x": 0.16, "y": 0.52, "radius": 22},
            Qt.Key.Key_C:     {"name": "C",     "sub": "Crouch", "x": 0.88, "y": 0.62, "radius": 20},
            Qt.Key.Key_Z:     {"name": "Z",     "sub": "Prone",  "x": 0.88, "y": 0.48, "radius": 20},
            Qt.Key.Key_R:     {"name": "R",     "sub": "Reload", "x": 0.84, "y": 0.66, "radius": 20},
        }
    },
    "moba": {
        "name": "MOBA (Mobile Legends / Wild Rift)",
        "keys": {
            Qt.Key.Key_Space: {"name": "Space", "sub": "Attack", "x": 0.88, "y": 0.82, "radius": 28},
            Qt.Key.Key_Q:     {"name": "Q",     "sub": "Skill 1","x": 0.72, "y": 0.80, "radius": 22},
            Qt.Key.Key_W:     {"name": "W",     "sub": "Skill 2","x": 0.78, "y": 0.68, "radius": 22},
            Qt.Key.Key_E:     {"name": "E",     "sub": "Ult",    "x": 0.86, "y": 0.62, "radius": 22},
        }
    },
    "custom": {
        "name": "Custom Mapping",
        "keys": {}
    }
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
        self.game_mode_enabled: bool = False
        self.joystick_pos = [0.18, 0.72]       # [rel_x, rel_y] within video frame
        self.joystick_radius = 0.11           # normalized radius based on video height
        self.joystick_opacity: float = 0.65   # HUD overlay opacity (0.1 to 1.0)
        self.joystick_profile: str = "rpg"    # Active game profile
        self.extra_keys_enabled: bool = True  # Show & inject mapped action keys
        self._pressed_wasd = set()
        self._pressed_action_keys = set()
        self._active_action_pointers = {}     # qt_key -> pointer_id
        self._joystick_active = False
        self._dragging_joystick = False
        self._last_joystick_coords = (0, 0)
        self._joystick_font: Optional[QFont] = None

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

        # Calculate actual video FPS
        self._frame_count += 1
        fps_elapsed = now - self._last_fps_calc_time
        if fps_elapsed >= 0.5:
            self._fps = self._frame_count / fps_elapsed
            self._frame_count = 0
            self._last_fps_calc_time = now

        # Create QImage from RGB buffer
        image = QImage(
            frame.data,
            frame.width,
            frame.height,
            frame.linesize,
            QImage.Format.Format_RGB888,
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

        # Calculate latency from socket arrival to render trigger
        latency_ms = max(0.0, (now - frame.receive_time) * 1000.0)
        self._last_latency_ms = latency_ms

        self._latency_samples.append(latency_ms)
        if len(self._latency_samples) > 30:
            self._latency_samples.pop(0)
        self._average_latency_ms = sum(self._latency_samples) / len(self._latency_samples)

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
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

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

        # Draw HUD overlay sparingly — every 15th paint (~2 Hz at 30 FPS)
        if self.show_hud:
            self._paint_count += 1
            if self._paint_count % 15 == 0:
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

        if self.game_mode_enabled and not self._overlay_message:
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
        aspect_ratio = self._device_width / self._device_height
        widget_ratio = widget_w / widget_h

        if widget_ratio > aspect_ratio:
            # Widget is wider than video -> pillarboxed (black bars left/right)
            video_h = widget_h
            video_w = int(video_h * aspect_ratio)
            x = (widget_w - video_w) // 2
            y = 0
        else:
            # Widget is taller than video -> letterboxed (black bars top/bottom)
            video_w = widget_w
            video_h = int(video_w / aspect_ratio)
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
            if self._joystick_active and self.control_manager:
                self.control_manager.handle_joystick_touch(
                    1, self._last_joystick_coords[0], self._last_joystick_coords[1],
                    self._device_width, self._device_height
                )
            self._joystick_active = False
            self._pressed_wasd.clear()
            self._pressed_action_keys.clear()
            self._active_action_pointers.clear()
        self.update()

    def update_game_settings(self, pos_x: float, pos_y: float, radius: float,
                             opacity: float, profile: str, extra_keys: bool):
        """Updates live game controller configuration."""
        self.joystick_pos = [max(0.05, min(0.95, pos_x)), max(0.05, min(0.95, pos_y))]
        self.joystick_radius = max(0.04, min(0.25, radius))
        self.joystick_opacity = max(0.1, min(1.0, opacity))
        self.joystick_profile = profile
        self.extra_keys_enabled = extra_keys
        self.update()

    def _update_wasd_joystick(self):
        """Calculates direction vector from active WASD keys and injects touch motion."""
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

        dev_cx = int(self.joystick_pos[0] * self._device_width)
        dev_cy = int(self.joystick_pos[1] * self._device_height)
        dev_radius = int(self.joystick_radius * self._device_height)

        if dx == 0.0 and dy == 0.0:
            if self._joystick_active:
                self._joystick_active = False
                if self.control_manager:
                    self.control_manager.handle_joystick_touch(
                        1, # ACTION_UP
                        self._last_joystick_coords[0], self._last_joystick_coords[1],
                        self._device_width, self._device_height
                    )
        else:
            target_x = max(0, min(self._device_width - 1, int(dev_cx + dx * dev_radius)))
            target_y = max(0, min(self._device_height - 1, int(dev_cy + dy * dev_radius)))
            self._last_joystick_coords = (target_x, target_y)

            if not self._joystick_active:
                self._joystick_active = True
                if self.control_manager:
                    self.control_manager.handle_joystick_touch(
                        0, # ACTION_DOWN at center
                        dev_cx, dev_cy,
                        self._device_width, self._device_height
                    )
            if self.control_manager:
                self.control_manager.handle_joystick_touch(
                    2, # ACTION_MOVE to offset
                    target_x, target_y,
                    self._device_width, self._device_height
                )

        self.update()

    def _draw_joystick_hud(self, painter: QPainter, v_rect: QRect):
        """Renders the sleek virtual analog joystick and action keys HUD overlay with customizable opacity."""
        opacity = max(0.1, min(1.0, getattr(self, "joystick_opacity", 0.65)))
        cx = v_rect.left() + int(self.joystick_pos[0] * v_rect.width())
        cy = v_rect.top() + int(self.joystick_pos[1] * v_rect.height())
        r = max(28, int(self.joystick_radius * v_rect.height()))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Outer base circle
        base_alpha = int(140 * opacity)
        painter.setBrush(QBrush(QColor(9, 13, 22, base_alpha)))
        border_alpha = int(220 * opacity)
        border_col = QColor(0, 210, 255, border_alpha) if self._joystick_active else QColor(100, 150, 240, int(120 * opacity))
        painter.setPen(QPen(border_col, 2.0 if not self._joystick_active else 2.5))
        painter.drawEllipse(QPoint(cx, cy), r, r)

        # Subtle crosshairs
        painter.setPen(QPen(QColor(255, 255, 255, int(40 * opacity)), 1))
        painter.drawLine(cx - r + 8, cy, cx + r - 8, cy)
        painter.drawLine(cx, cy - r + 8, cx, cy + r - 8)

        # WASD Key indicators around circle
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

        # Inner stick knob offset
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
            inv = 1.0 / math.hypot(dx, dy)
            dx *= inv
            dy *= inv

        knob_r = int(r * 0.40)
        knob_cx = cx + int(dx * (r * 0.65))
        knob_cy = cy + int(dy * (r * 0.65))

        knob_fill = QColor(0, 210, 255, int(200 * opacity)) if self._joystick_active else QColor(19, 27, 46, int(180 * opacity))
        painter.setBrush(QBrush(knob_fill))
        painter.setPen(QPen(QColor(255, 255, 255, int(240 * opacity)) if self._joystick_active else QColor(0, 210, 255, int(160 * opacity)), 2))
        painter.drawEllipse(QPoint(knob_cx, knob_cy), knob_r, knob_r)

        # Draw Action Keys if enabled
        if getattr(self, "extra_keys_enabled", True):
            prof = GAME_PROFILES.get(self.joystick_profile, GAME_PROFILES["rpg"])
            action_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            for k_enum, kinfo in prof.get("keys", {}).items():
                kx = v_rect.left() + int(kinfo["x"] * v_rect.width())
                ky = v_rect.top() + int(kinfo["y"] * v_rect.height())
                kr = kinfo.get("radius", 22)
                is_pressed = k_enum in self._pressed_action_keys

                if is_pressed:
                    painter.setBrush(QBrush(QColor(0, 242, 155, int(220 * opacity))))
                    painter.setPen(QPen(QColor(255, 255, 255, int(255 * opacity)), 2))
                    painter.drawEllipse(QPoint(kx, ky), kr + 2, kr + 2)
                    painter.setFont(action_font)
                    painter.setPen(QColor(0, 0, 0, int(255 * opacity)))
                    painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, kinfo["name"])
                else:
                    painter.setBrush(QBrush(QColor(14, 21, 38, int(160 * opacity))))
                    painter.setPen(QPen(QColor(0, 210, 255, int(140 * opacity)), 1.5))
                    painter.drawEllipse(QPoint(kx, ky), kr, kr)
                    painter.setFont(action_font)
                    painter.setPen(QColor(241, 245, 249, int(230 * opacity)))
                    painter.drawText(QRect(kx - kr, ky - kr, kr * 2, kr * 2), Qt.AlignmentFlag.AlignCenter, kinfo["name"])

        # Subtle game mode badge
        badge_rect = QRect(v_rect.left() + 12, v_rect.top() + 12, 330, 24)
        painter.setBrush(QBrush(QColor(9, 13, 22, int(180 * opacity))))
        painter.setPen(QPen(QColor(0, 242, 155, int(150 * opacity)), 1))
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QColor(0, 242, 155, int(230 * opacity)))
        badge_font = QFont("Segoe UI", 8)
        painter.setFont(badge_font)
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"🎮 Game Mode [{self.joystick_profile.upper()}] • Klik Kanan Geser WASD")

        painter.restore()

    # -------------------------------------------------------------------------
    # Mouse & Keyboard Event Overrides
    # -------------------------------------------------------------------------

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, 'position') else event.pos()
        v_rect = self.get_video_rect()

        if self.game_mode_enabled and v_rect.contains(int(pos.x()), int(pos.y())):
            cx = v_rect.left() + int(self.joystick_pos[0] * v_rect.width())
            cy = v_rect.top() + int(self.joystick_pos[1] * v_rect.height())
            r = max(28, int(self.joystick_radius * v_rect.height()))
            dist = math.hypot(pos.x() - cx, pos.y() - cy)
            if dist <= r * 1.3 and (event.button() == Qt.MouseButton.RightButton or (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
                self._dragging_joystick = True
                event.accept()
                return

        coords = self.widget_to_device_coords(int(pos.x()), int(pos.y()))
        if coords:
            self._last_touch_pos = coords
            self._last_move_send_time = time.perf_counter()
            self._mouse_down = True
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

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, 'position') else event.pos()
        v_rect = self.get_video_rect()

        if self._dragging_joystick and v_rect.width() > 0 and v_rect.height() > 0:
            rx = (pos.x() - v_rect.left()) / v_rect.width()
            ry = (pos.y() - v_rect.top()) / v_rect.height()
            self.joystick_pos[0] = max(0.08, min(0.92, rx))
            self.joystick_pos[1] = max(0.08, min(0.92, ry))
            self.update()
            event.accept()
            return

        if self._mouse_down:
            coords = self.widget_to_device_coords(int(pos.x()), int(pos.y()))
            if not coords:
                # Clamp coordinates to device boundaries if dragged outside
                rel_x = max(0, min(v_rect.width(), int(pos.x()) - v_rect.left()))
                rel_y = max(0, min(v_rect.height(), int(pos.y()) - v_rect.top()))
                dx = int((rel_x / max(1, v_rect.width())) * self._device_width)
                dy = int((rel_y / max(1, v_rect.height())) * self._device_height)
                coords = (max(0, min(self._device_width - 1, dx)),
                          max(0, min(self._device_height - 1, dy)))

            now = time.perf_counter()
            # Throttle mouse move events to ~100 Hz (10ms minimum interval) and ignore identical coordinates
            if coords != self._last_touch_pos and (now - self._last_move_send_time) >= 0.010:
                self._last_move_send_time = now
                self._last_touch_pos = coords
                if self.control_manager:
                    self.control_manager.handle_mouse_move(
                        coords[0], coords[1], self._device_width, self._device_height, buttons=1
                    )
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging_joystick:
            self._dragging_joystick = False
            self.joystick_repositioned.emit(self.joystick_pos[0], self.joystick_pos[1])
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
        """Accumulates scroll deltas and sends at most every _WHEEL_THROTTLE_MS.
        Prevents flooding the control socket with per-tick sends that block the UI thread."""
        pos = event.position() if hasattr(event, 'position') else event.pos()
        coords = self.widget_to_device_coords(int(pos.x()), int(pos.y())) or self._last_touch_pos
        self._last_touch_pos = coords
        self._wheel_accum_h += event.angleDelta().x() / 120.0
        self._wheel_accum_v += event.angleDelta().y() / 120.0

        now = time.perf_counter()
        elapsed_ms = (now - self._last_wheel_send_time) * 1000.0

        if elapsed_ms >= self._WHEEL_THROTTLE_MS:
            # Enough time has passed — send immediately
            self._flush_wheel()
        else:
            # Schedule a deferred flush so the accumulated scroll is never lost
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
        # If last touch position was unset, invalid, or on border, default to screen center
        if tx <= 5 or ty <= 5 or tx >= self._device_width - 5 or ty >= self._device_height - 5:
            tx = self._device_width // 2
            ty = self._device_height // 2

        self.control_manager.handle_wheel(
            tx, ty,
            self._device_width, self._device_height,
            h_scroll=h, v_scroll=v
        )

    def keyPressEvent(self, event):
        if self.game_mode_enabled:
            # 1. Directional WASD analog movement
            if event.key() in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
                if not event.isAutoRepeat():
                    self._pressed_wasd.add(event.key())
                    self._update_wasd_joystick()
                event.accept()
                return

            # 2. Extra action buttons (Space, Shift, Q, E, etc.)
            if getattr(self, "extra_keys_enabled", True):
                prof = GAME_PROFILES.get(self.joystick_profile, GAME_PROFILES["rpg"])
                key_cfg = prof.get("keys", {}).get(event.key())
                if key_cfg and not event.isAutoRepeat():
                    self._pressed_action_keys.add(event.key())
                    pid = 2
                    self._active_action_pointers[event.key()] = pid
                    dev_x = int(key_cfg["x"] * self._device_width)
                    dev_y = int(key_cfg["y"] * self._device_height)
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

        if self.control_manager:
            qt_key = event.key()
            text = event.text()
            modifiers = int(event.modifiers().value)
            self.control_manager.handle_key_press(qt_key, text, modifiers)
        event.accept()

    def keyReleaseEvent(self, event):
        if self.game_mode_enabled:
            if event.key() in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
                if not event.isAutoRepeat():
                    self._pressed_wasd.discard(event.key())
                    self._update_wasd_joystick()
                event.accept()
                return

            if getattr(self, "extra_keys_enabled", True):
                prof = GAME_PROFILES.get(self.joystick_profile, GAME_PROFILES["rpg"])
                key_cfg = prof.get("keys", {}).get(event.key())
                if key_cfg and not event.isAutoRepeat():
                    self._pressed_action_keys.discard(event.key())
                    pid = self._active_action_pointers.pop(event.key(), 2)
                    dev_x = int(key_cfg["x"] * self._device_width)
                    dev_y = int(key_cfg["y"] * self._device_height)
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
