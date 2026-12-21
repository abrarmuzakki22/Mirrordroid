# client/control_manager.py
# High-level control and two-way clipboard coordinator.
# Handles mouse interaction, multi-touch pinch simulation, keyboard translation,
# and bidirectional desktop-device clipboard synchronization.

import logging
import socket
import sys
import threading
from typing import Callable, Optional, Tuple

try:
    from PySide6.QtCore import QObject, Signal, Qt
    from PySide6.QtWidgets import QApplication
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class Signal:
        def __init__(self, *args, **kwargs): pass
        def emit(self, *args, **kwargs): pass
        def connect(self, slot): pass
        def disconnect(self, *args): pass
    class QObject:
        pass
    class Qt:
        pass

from client.control import (
    ACTION_DOWN,
    ACTION_MOVE,
    ACTION_UP,
    AMETA_CTRL_ON,
    AMETA_SHIFT_ON,
    KEYCODE_BACK,
    KEYCODE_HOME,
    KEYCODE_APP_SWITCH,
    KEYCODE_POWER,
    KEYCODE_VOLUME_UP,
    KEYCODE_VOLUME_DOWN,
    ControlSender,
    map_qt_key_to_android,
)
from client.stream import ControlSocketReader

logger = logging.getLogger("mirrordroid.control_manager")


def is_windows_key_physically_down() -> bool:
    """Detects whether Windows key (VK_LWIN/VK_RWIN) is physically held down on Windows OS."""
    if sys.platform == "win32":
        try:
            import ctypes
            u32 = ctypes.windll.user32
            if (u32.GetAsyncKeyState(0x5B) & 0x8000) or (u32.GetAsyncKeyState(0x5C) & 0x8000):
                return True
        except Exception:
            pass
    return False


class ControlManager(QObject if PYSIDE_AVAILABLE else object):
    """
    Coordinates control message sending, touch gestures, keyboard injection,
    and two-way clipboard synchronization with an Android device.
    """
    # Signals for UI notifications
    device_rotated_signal = Signal(int, int)  # new_width, new_height
    clipboard_received_signal = Signal(str)   # text
    screen_power_state_signal = Signal(int)   # mode (0=OFF, 2=ON)

    def __init__(self, host: str = "127.0.0.1", port: int = 27184, parent=None):
        if PYSIDE_AVAILABLE:
            super().__init__(parent)
            self.clipboard_received_signal.connect(
                self._apply_clipboard_to_desktop,
                Qt.ConnectionType.QueuedConnection
            )
        self.host = host
        self.port = port

        self.sender: Optional[ControlSender] = None
        self.reader: Optional[ControlSocketReader] = None
        self._last_synced_clipboard: str = ""
        self._cached_clipboard: str = ""
        self._sync_clipboard_enabled: bool = True
        self._connected = False

        # Multi-touch tracking (Ctrl+Drag pinch zoom simulation)
        self._pinch_active = False

    def connect(self, timeout: float = 5.0):
        """Connects to the control socket and starts background reader."""
        try:
            self.reader = ControlSocketReader(host=self.host, port=self.port)
            self.reader.connect(timeout=timeout)
            
            # Setup reverse message listeners
            self.reader.on_clipboard = self._on_device_clipboard_received
            self.reader.on_device_rotated = self._on_device_rotated
            self.reader.on_screen_power_state = self._on_device_screen_power_state
            self.reader.start_reading()

            sock = self.reader.get_socket()
            if sock:
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                self.sender = ControlSender(sock)

            self._connected = True
            logger.info("ControlManager connected successfully.")

            # Bind desktop clipboard change listener if running under Qt
            if PYSIDE_AVAILABLE:
                clipboard = QApplication.clipboard()
                if clipboard:
                    clipboard.dataChanged.connect(self._on_desktop_clipboard_changed)

        except Exception as e:
            logger.warning(f"ControlManager failed to connect: {e}")
            self._connected = False

    @classmethod
    def from_connected_socket(cls, sock: socket.socket, host: str = "apk", port: int = 27191, parent=None) -> "ControlManager":
        """Wraps an already-accepted control socket from MirrorDroid Mobile APK."""
        mgr = cls(host=host, port=port, parent=parent)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        mgr.sender = ControlSender(sock)
        mgr._connected = True
        mgr._clipboard_bound = False
        if PYSIDE_AVAILABLE:
            try:
                clipboard = QApplication.clipboard()
                if clipboard:
                    clipboard.dataChanged.connect(mgr._on_desktop_clipboard_changed)
                    mgr._clipboard_bound = True
            except Exception:
                pass
        return mgr

    @property
    def is_connected(self) -> bool:
        return self._connected and self.sender is not None

    # -------------------------------------------------------------------------
    # Mouse & Touch Handling
    # -------------------------------------------------------------------------

    def handle_mouse_press(self, x: int, y: int, screen_w: int, screen_h: int,
                           button: int, is_ctrl_pressed: bool):
        """
        Handles mouse press in device coordinates.
        Left button: touch DOWN (single-touch or dual-touch pinch if Ctrl pressed).
        Right button: Back or turn screen on.
        Middle button: Home.
        """
        if not self.sender:
            return

        # Right click = Back / Screen on
        if button == 2:  # Right button
            self.sender.back_or_screen_on()
            return

        # Middle click = Home
        if button == 4:  # Middle button
            self.sender.press_home()
            return

        # Left click = Touch
        if button == 1:
            if is_ctrl_pressed:
                # Start multi-touch pinch simulation
                self._pinch_active = True
                cx, cy = screen_w // 2, screen_h // 2
                # Pointer 0: actual mouse position
                self.sender.inject_touch(ACTION_DOWN, 0, x, y, screen_w, screen_h, pressure=0xFFFF, buttons=1)
                # Pointer 1: mirrored point across center
                m_x = max(0, min(screen_w - 1, 2 * cx - x))
                m_y = max(0, min(screen_h - 1, 2 * cy - y))
                self.sender.inject_touch(ACTION_DOWN, 1, m_x, m_y, screen_w, screen_h, pressure=0xFFFF, buttons=1)
            else:
                self._pinch_active = False
                self.sender.inject_touch(ACTION_DOWN, 0, x, y, screen_w, screen_h, pressure=0xFFFF, buttons=1)

    def handle_mouse_move(self, x: int, y: int, screen_w: int, screen_h: int, buttons: int):
        """Handles mouse move / drag."""
        if not self.sender:
            return

        if self._pinch_active:
            cx, cy = screen_w // 2, screen_h // 2
            self.sender.inject_touch(ACTION_MOVE, 0, x, y, screen_w, screen_h, pressure=0xFFFF, buttons=buttons)
            m_x = max(0, min(screen_w - 1, 2 * cx - x))
            m_y = max(0, min(screen_h - 1, 2 * cy - y))
            self.sender.inject_touch(ACTION_MOVE, 1, m_x, m_y, screen_w, screen_h, pressure=0xFFFF, buttons=buttons)
        else:
            self.sender.inject_touch(ACTION_MOVE, 0, x, y, screen_w, screen_h, pressure=0xFFFF, buttons=buttons)

    def handle_mouse_release(self, x: int, y: int, screen_w: int, screen_h: int, button: int):
        """Handles mouse release."""
        if not self.sender:
            return

        if button == 1:
            if self._pinch_active:
                cx, cy = screen_w // 2, screen_h // 2
                self.sender.inject_touch(ACTION_UP, 0, x, y, screen_w, screen_h, pressure=0, buttons=0)
                m_x = max(0, min(screen_w - 1, 2 * cx - x))
                m_y = max(0, min(screen_h - 1, 2 * cy - y))
                self.sender.inject_touch(ACTION_UP, 1, m_x, m_y, screen_w, screen_h, pressure=0, buttons=0)
                self._pinch_active = False
            else:
                self.sender.inject_touch(ACTION_UP, 0, x, y, screen_w, screen_h, pressure=0, buttons=0)

    def handle_wheel(self, x: int, y: int, screen_w: int, screen_h: int,
                     h_scroll: float, v_scroll: float):
        """Handles mouse wheel scroll."""
        if not self.sender:
            return
        self.sender.inject_scroll(x, y, screen_w, screen_h, h_scroll=h_scroll, v_scroll=v_scroll)

    # -------------------------------------------------------------------------
    # Keyboard & Text Handling
    # -------------------------------------------------------------------------

    def handle_key_press(self, qt_key: int, text: str, modifiers: int):
        """
        Translates a Qt key press event into an Android keycode or text injection.
        """
        if not self.sender:
            return

        # Ignore standalone modifier keys (Shift, Ctrl, Meta, Alt, CapsLock)
        if qt_key in (0x01000020, 0x01000021, 0x01000022, 0x01000023, 0x01000024):
            return

        # Ignore Windows key (Meta) combinations (e.g. Win+Shift+S Snipping Tool)
        if bool(modifiers & 0x10000000) or qt_key == 0x01000022 or is_windows_key_physically_down():
            return

        ctrl_pressed = bool(modifiers & 0x04000000)
        shift_pressed = bool(modifiers & 0x02000000)

        # 1. Shortcuts
        if ctrl_pressed:
            if qt_key == 0x56:  # 'V' -> Paste
                if shift_pressed:
                    # Ctrl+Shift+V: inject clipboard text as keystrokes
                    clip_text = self.get_desktop_clipboard()
                    if clip_text:
                        self.sender.inject_text(clip_text)
                else:
                    # Ctrl+V: sync clipboard and paste
                    clip_text = self.get_desktop_clipboard()
                    if clip_text:
                        self.sender.set_clipboard(clip_text, paste=True)
                return

            if qt_key == 0x43:  # 'C' -> Copy
                self.sender.inject_keycode_press(278)  # KEYCODE_COPY
                return

            if qt_key == 0x58:  # 'X' -> Cut
                self.sender.inject_keycode_press(277)  # KEYCODE_CUT
                return

            if qt_key == 0x41:  # 'A' -> Select All
                self.sender.inject_keycode_press(29, metastate=AMETA_CTRL_ON)  # KEYCODE_A + Ctrl
                return

            if qt_key == 0x50:  # 'P' -> Power
                self.sender.press_power()
                return

            if qt_key == 0x52:  # 'R' -> Rotate
                self.sender.rotate_device()
                return

        # 2. Text input: if printable characters are typed without Ctrl/Alt
        if text and not ctrl_pressed and not (modifiers & 0x08000000):
            # Printable character (includes Unicode, emoji, foreign characters)
            # Avoid sending control characters
            if ord(text[0]) >= 32 and text != "\r" and text != "\n":
                self.sender.inject_text(text)
                return

        # 3. Special keys (Enter, Backspace, Delete, Arrows, Tab, Esc)
        android_key, metastate = map_qt_key_to_android(qt_key, modifiers)
        if android_key != 0:
            self.sender.inject_keycode_press(android_key, metastate=metastate)

    # -------------------------------------------------------------------------
    # Bidirectional Clipboard Synchronization
    # -------------------------------------------------------------------------

    def get_desktop_clipboard(self) -> str:
        """Retrieves text from desktop OS clipboard (with cached fallback)."""
        if PYSIDE_AVAILABLE:
            cb = QApplication.clipboard()
            if cb:
                t = cb.text()
                if t:
                    return t
        return self._cached_clipboard

    def set_desktop_clipboard(self, text: str):
        """Sets text on desktop OS clipboard and updates cache."""
        self._cached_clipboard = text
        if PYSIDE_AVAILABLE:
            cb = QApplication.clipboard()
            if cb:
                cb.setText(text)

    def _on_desktop_clipboard_changed(self):
        """Invoked when user copies something on the desktop computer."""
        if not self._sync_clipboard_enabled or not self.sender:
            return

        text = self.get_desktop_clipboard()
        if text and text != self._last_synced_clipboard:
            self._last_synced_clipboard = text
            logger.debug(f"Syncing desktop clipboard to Android ({len(text)} chars)")
            try:
                self.sender.set_clipboard(text, paste=False)
            except Exception as e:
                logger.error(f"Failed to sync clipboard to device: {e}")

    def _on_device_clipboard_received(self, text: str):
        """Invoked when device sends a CLIPBOARD reverse message (from reader thread)."""
        logger.info(f"Received clipboard from Android device ({len(text)} chars)")
        if text != self._last_synced_clipboard:
            self._last_synced_clipboard = text
            if PYSIDE_AVAILABLE:
                self.clipboard_received_signal.emit(text)

    def _apply_clipboard_to_desktop(self, text: str):
        """Runs on the Qt GUI main thread to safely update OS clipboard."""
        self._sync_clipboard_enabled = False
        try:
            self.set_desktop_clipboard(text)
        finally:
            self._sync_clipboard_enabled = True

    def _on_device_rotated(self, width: int, height: int):
        """Invoked when device orientation changes."""
        logger.info(f"Device rotation notification received: {width}x{height}")
        if PYSIDE_AVAILABLE:
            self.device_rotated_signal.emit(width, height)

    def _on_device_screen_power_state(self, mode: int):
        """Invoked when device physical Power button restores/changes screen power state."""
        logger.info(f"Device screen power state notification received: {mode}")
        if PYSIDE_AVAILABLE:
            self.screen_power_state_signal.emit(mode)

    # -------------------------------------------------------------------------
    # Convenience Navigation Methods
    # -------------------------------------------------------------------------

    def press_back(self):
        if self.sender:
            self.sender.press_back()

    def press_home(self):
        if self.sender:
            self.sender.press_home()

    def press_recents(self):
        if self.sender:
            self.sender.press_recents()

    def press_power(self):
        if self.sender:
            self.sender.press_power()

    def press_volume_up(self):
        if self.sender:
            self.sender.press_volume_up()

    def press_volume_down(self):
        if self.sender:
            self.sender.press_volume_down()

    def rotate_device(self):
        if self.sender:
            self.sender.rotate_device()

    def set_screen_power_mode(self, mode: int) -> bool:
        """Sets phone screen power mode: 0 = OFF (power saver), 2 = NORMAL."""
        if self.sender:
            try:
                sent = self.sender.set_screen_power_mode(mode)
                if sent is not False:
                    logger.info(f"Screen power mode set to {mode}")
                    return True
            except Exception as e:
                logger.warning(f"Failed to set screen power mode: {e}")
        return False

    def handle_joystick_touch(self, action: int, x: int, y: int, screen_w: int, screen_h: int):
        """Injects joystick touch event on pointer 1 for WASD game controls."""
        if not self.sender:
            return
        try:
            self.sender.inject_touch(
                action=action,
                pointer_id=1,
                x=x,
                y=y,
                screen_w=screen_w,
                screen_h=screen_h,
                pressure=0xFFFF if action != ACTION_UP else 0,
                buttons=1 if action != ACTION_UP else 0
            )
        except Exception as e:
            logger.warning(f"Failed to inject joystick event: {e}")

    def close(self):
        """Closes control connections."""
        if not self._connected:
            return
        self._connected = False
        if PYSIDE_AVAILABLE and getattr(self, "_clipboard_bound", False):
            try:
                clipboard = QApplication.clipboard()
                if clipboard:
                    clipboard.dataChanged.disconnect(self._on_desktop_clipboard_changed)
            except Exception:
                pass
            self._clipboard_bound = False
        if self.reader:
            try:
                self.reader.close()
            except Exception:
                pass
            self.reader = None
        if self.sender:
            try:
                self.sender.close()
            except Exception:
                pass
            self.sender = None
