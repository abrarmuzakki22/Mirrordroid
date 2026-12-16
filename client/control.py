# client/control.py
# Control message builder and sender.
# Serializes mouse, touch, scroll, key, text, and system events into the
# binary control protocol and sends them over the control socket.

import logging
import socket
import struct
from typing import Optional, Tuple

logger = logging.getLogger("mirrordroid.control")

# Control message types (client → server)
TYPE_INJECT_KEYCODE = 0
TYPE_INJECT_TEXT = 1
TYPE_INJECT_TOUCH = 2
TYPE_INJECT_SCROLL = 3
TYPE_BACK_OR_SCREEN_ON = 4
TYPE_EXPAND_NOTIFICATION_PANEL = 5
TYPE_COLLAPSE_NOTIFICATION_PANEL = 6
TYPE_SET_CLIPBOARD = 7
TYPE_SET_SCREEN_POWER_MODE = 8
TYPE_ROTATE_DEVICE = 9

# Android MotionEvent actions
ACTION_DOWN = 0
ACTION_UP = 1
ACTION_MOVE = 2

# Android KeyEvent keycodes
KEYCODE_UNKNOWN = 0
KEYCODE_HOME = 3
KEYCODE_BACK = 4
KEYCODE_0 = 7
KEYCODE_1 = 8
KEYCODE_2 = 9
KEYCODE_3 = 10
KEYCODE_4 = 11
KEYCODE_5 = 12
KEYCODE_6 = 13
KEYCODE_7 = 14
KEYCODE_8 = 15
KEYCODE_9 = 16
KEYCODE_STAR = 17
KEYCODE_POUND = 18
KEYCODE_DPAD_UP = 19
KEYCODE_DPAD_DOWN = 20
KEYCODE_DPAD_LEFT = 21
KEYCODE_DPAD_RIGHT = 22
KEYCODE_DPAD_CENTER = 23
KEYCODE_VOLUME_UP = 24
KEYCODE_VOLUME_DOWN = 25
KEYCODE_POWER = 26
KEYCODE_CAMERA = 27
KEYCODE_CLEAR = 28
KEYCODE_A = 29
KEYCODE_B = 30
KEYCODE_C = 31
KEYCODE_D = 32
KEYCODE_E = 33
KEYCODE_F = 34
KEYCODE_G = 35
KEYCODE_H = 36
KEYCODE_I = 37
KEYCODE_J = 38
KEYCODE_K = 39
KEYCODE_L = 40
KEYCODE_M = 41
KEYCODE_N = 42
KEYCODE_O = 43
KEYCODE_P = 44
KEYCODE_Q = 45
KEYCODE_R = 46
KEYCODE_S = 47
KEYCODE_T = 48
KEYCODE_U = 49
KEYCODE_V = 50
KEYCODE_W = 51
KEYCODE_X = 52
KEYCODE_Y = 53
KEYCODE_Z = 54
KEYCODE_COMMA = 55
KEYCODE_PERIOD = 56
KEYCODE_ALT_LEFT = 57
KEYCODE_ALT_RIGHT = 58
KEYCODE_SHIFT_LEFT = 59
KEYCODE_SHIFT_RIGHT = 60
KEYCODE_TAB = 61
KEYCODE_SPACE = 62
KEYCODE_ENTER = 66
KEYCODE_DEL = 67  # Backspace
KEYCODE_GRAVE = 68
KEYCODE_MINUS = 69
KEYCODE_EQUALS = 70
KEYCODE_LEFT_BRACKET = 71
KEYCODE_RIGHT_BRACKET = 72
KEYCODE_BACKSLASH = 73
KEYCODE_SEMICOLON = 74
KEYCODE_APOSTROPHE = 75
KEYCODE_SLASH = 76
KEYCODE_AT = 77
KEYCODE_MENU = 82
KEYCODE_PAGE_UP = 92
KEYCODE_PAGE_DOWN = 93
KEYCODE_ESCAPE = 111
KEYCODE_FORWARD_DEL = 112
KEYCODE_CTRL_LEFT = 113
KEYCODE_CTRL_RIGHT = 114
KEYCODE_CAPS_LOCK = 115
KEYCODE_SCROLL_LOCK = 116
KEYCODE_META_LEFT = 117
KEYCODE_META_RIGHT = 118
KEYCODE_MOVE_HOME = 122
KEYCODE_MOVE_END = 123
KEYCODE_INSERT = 124
KEYCODE_APP_SWITCH = 187  # Recents
KEYCODE_CUT = 277
KEYCODE_COPY = 278
KEYCODE_PASTE = 279

# Android metastates
AMETA_NONE = 0
AMETA_ALT_ON = 0x02
AMETA_ALT_LEFT_ON = 0x10
AMETA_ALT_RIGHT_ON = 0x20
AMETA_SHIFT_ON = 0x01
AMETA_SHIFT_LEFT_ON = 0x40
AMETA_SHIFT_RIGHT_ON = 0x80
AMETA_SYM_ON = 0x04
AMETA_FUNCTION_ON = 0x08
AMETA_CTRL_ON = 0x1000
AMETA_CTRL_LEFT_ON = 0x2000
AMETA_CTRL_RIGHT_ON = 0x4000
AMETA_META_ON = 0x10000
AMETA_META_LEFT_ON = 0x20000
AMETA_META_RIGHT_ON = 0x40000
AMETA_CAPS_LOCK_ON = 0x100000
AMETA_NUM_LOCK_ON = 0x200000
AMETA_SCROLL_LOCK_ON = 0x400000

# Limits
MAX_TEXT_LENGTH = 300
MAX_CLIPBOARD_SIZE = 262_144


class ControlSender:
    """
    Sends control messages to the MirrorDroid server.
    
    All methods serialize their arguments into the binary protocol format
    and send them over the TCP socket.
    
    Usage:
        sender = ControlSender(sock)
        sender.inject_touch(ACTION_DOWN, 0, 540, 960, 1080, 1920)
        sender.inject_keycode(ACTION_DOWN, KEYCODE_HOME)
        sender.inject_text("hello")
    """

    def __init__(self, sock: socket.socket):
        self._socket = sock
        # Disable Nagle for low-latency control messages
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def inject_keycode(self, action: int, keycode: int,
                       repeat: int = 0, metastate: int = 0):
        """
        Injects a key event.
        
        Args:
            action: 0=DOWN, 1=UP
            keycode: Android KeyEvent keycode
            repeat: Repeat count
            metastate: Meta state flags (Shift, Ctrl, etc.)
        """
        msg = struct.pack('>BBiII',
                          TYPE_INJECT_KEYCODE,
                          action,
                          keycode,
                          repeat,
                          metastate)
        self._send(msg)

    def inject_keycode_press(self, keycode: int, metastate: int = 0):
        """Convenience: sends both DOWN and UP for a keycode."""
        self.inject_keycode(ACTION_DOWN, keycode, metastate=metastate)
        self.inject_keycode(ACTION_UP, keycode, metastate=metastate)

    def inject_text(self, text: str):
        """
        Injects text as key events.
        Text is split into chunks of MAX_TEXT_LENGTH bytes if needed.
        """
        encoded = text.encode('utf-8')

        # Split into chunks
        for i in range(0, len(encoded), MAX_TEXT_LENGTH):
            chunk = encoded[i:i + MAX_TEXT_LENGTH]
            msg = struct.pack('>BI', TYPE_INJECT_TEXT, len(chunk))
            msg += chunk
            self._send(msg)

    def inject_touch(self, action: int, pointer_id: int,
                     x: int, y: int,
                     screen_w: int, screen_h: int,
                     pressure: int = 0xFFFF,
                     buttons: int = 0):
        """
        Injects a touch/mouse event.
        
        Args:
            action: MotionEvent action (DOWN=0, UP=1, MOVE=2)
            pointer_id: Unique pointer identifier
            x, y: Coordinates in the client's video frame pixels
            screen_w, screen_h: Client's current video frame dimensions
            pressure: Pressure value (0-0xFFFF)
            buttons: MotionEvent button state
        """
        msg = struct.pack('>BBQiiHHHI',
                          TYPE_INJECT_TOUCH,
                          action,
                          pointer_id,
                          x, y,
                          screen_w, screen_h,
                          pressure,
                          buttons)
        self._send(msg)

    def inject_scroll(self, x: int, y: int,
                      screen_w: int, screen_h: int,
                      h_scroll: float = 0.0, v_scroll: float = 0.0,
                      buttons: int = 0):
        """
        Injects a scroll event.
        
        Args:
            x, y: Coordinates in client video frame pixels
            screen_w, screen_h: Client's current video frame dimensions
            h_scroll: Horizontal scroll amount (-1.0 to 1.0 typical)
            v_scroll: Vertical scroll amount (-1.0 to 1.0 typical)
            buttons: Button state
        """
        # Convert float scroll to fixed-point 16.16
        h_fixed = int(h_scroll * 65536)
        v_fixed = int(v_scroll * 65536)

        msg = struct.pack('>BiiHHiiI',
                          TYPE_INJECT_SCROLL,
                          x, y,
                          screen_w, screen_h,
                          h_fixed, v_fixed,
                          buttons)
        self._send(msg)

    def back_or_screen_on(self, action: int = ACTION_DOWN):
        """
        Sends BACK_OR_SCREEN_ON.
        If the screen is off, turns it on. If on, presses Back.
        """
        msg = struct.pack('>BB', TYPE_BACK_OR_SCREEN_ON, action)
        self._send(msg)

    def expand_notification_panel(self):
        """Expands the notification panel."""
        msg = struct.pack('>B', TYPE_EXPAND_NOTIFICATION_PANEL)
        self._send(msg)

    def collapse_notification_panel(self):
        """Collapses the notification panel."""
        msg = struct.pack('>B', TYPE_COLLAPSE_NOTIFICATION_PANEL)
        self._send(msg)

    def set_clipboard(self, text: str, paste: bool = False):
        """
        Sets the device clipboard.
        
        Args:
            text: Clipboard text
            paste: If True, also simulate a paste action on the device
        """
        encoded = text.encode('utf-8')
        if len(encoded) > MAX_CLIPBOARD_SIZE:
            encoded = encoded[:MAX_CLIPBOARD_SIZE]
            logger.warning("Clipboard text truncated to 256 KiB")

        msg = struct.pack('>BBI',
                          TYPE_SET_CLIPBOARD,
                          1 if paste else 0,
                          len(encoded))
        msg += encoded
        self._send(msg)

    def set_screen_power_mode(self, mode: int) -> bool:
        """
        Sets the screen power mode.
        0 = OFF, 2 = NORMAL
        """
        msg = struct.pack('>BB', TYPE_SET_SCREEN_POWER_MODE, mode)
        return self._send(msg)

    def rotate_device(self):
        """Requests the device to auto-rotate."""
        msg = struct.pack('>B', TYPE_ROTATE_DEVICE)
        self._send(msg)

    def press_back(self):
        """Convenience: press Back key."""
        self.inject_keycode_press(KEYCODE_BACK)

    def press_home(self):
        """Convenience: press Home key."""
        self.inject_keycode_press(KEYCODE_HOME)

    def press_recents(self):
        """Convenience: press Recents/App Switch key."""
        self.inject_keycode_press(KEYCODE_APP_SWITCH)

    def press_power(self):
        """Convenience: press Power key."""
        self.inject_keycode_press(KEYCODE_POWER)

    def press_volume_up(self):
        """Convenience: press Volume Up."""
        self.inject_keycode_press(KEYCODE_VOLUME_UP)

    def press_volume_down(self):
        """Convenience: press Volume Down."""
        self.inject_keycode_press(KEYCODE_VOLUME_DOWN)

    def _send(self, data: bytes) -> bool:
        """Sends data over the socket, handling partial sends."""
        if self._socket is None:
            return False
        try:
            total_sent = 0
            while total_sent < len(data):
                sent = self._socket.send(data[total_sent:])
                if sent == 0:
                    raise ConnectionError("Control socket closed")
                total_sent += sent
            return True
        except (ConnectionError, OSError, BrokenPipeError) as e:
            logger.error(f"Failed to send control message: {e}")
            return False

    def close(self):
        """Closes the control socket."""
        sock = self._socket
        self._socket = None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass


QT_TO_ANDROID_KEY_MAP = {
    # Whitespace and Editing
    0x01000004: KEYCODE_ENTER,        # Qt.Key_Return
    0x01000005: KEYCODE_ENTER,        # Qt.Key_Enter
    0x01000003: KEYCODE_DEL,          # Qt.Key_Backspace
    0x01000007: KEYCODE_FORWARD_DEL,  # Qt.Key_Delete
    0x01000001: KEYCODE_TAB,          # Qt.Key_Tab
    0x01000002: KEYCODE_TAB,          # Qt.Key_Backtab
    0x01000000: KEYCODE_BACK,         # Qt.Key_Escape -> Android Back
    0x20: KEYCODE_SPACE,              # Qt.Key_Space

    # Navigation & DPAD
    0x01000012: KEYCODE_DPAD_LEFT,    # Qt.Key_Left
    0x01000013: KEYCODE_DPAD_UP,      # Qt.Key_Up
    0x01000014: KEYCODE_DPAD_RIGHT,   # Qt.Key_Right
    0x01000015: KEYCODE_DPAD_DOWN,    # Qt.Key_Down
    0x01000010: KEYCODE_MOVE_HOME,    # Qt.Key_Home
    0x01000011: KEYCODE_MOVE_END,     # Qt.Key_End
    0x01000016: KEYCODE_PAGE_UP,      # Qt.Key_PageUp
    0x01000017: KEYCODE_PAGE_DOWN,    # Qt.Key_PageDown
    0x01000006: KEYCODE_INSERT,       # Qt.Key_Insert
    0x01000055: KEYCODE_MENU,         # Qt.Key_Menu

    # System & Media
    0x01000072: KEYCODE_VOLUME_UP,    # Qt.Key_VolumeUp (0x01000072)
    0x01000070: KEYCODE_VOLUME_DOWN,  # Qt.Key_VolumeDown (0x01000070)
    0x01000071: 164,                  # Qt.Key_VolumeMute -> KEYCODE_VOLUME_MUTE (164)
}


def map_qt_key_to_android(qt_key: int, qt_modifiers: int = 0) -> Tuple[int, int]:
    """
    Maps a Qt key code and modifier bitmask to (android_keycode, android_metastate).
    Returns (0, metastate) if unmapped.
    """
    metastate = 0
    # Qt modifiers: Shift=0x02000000, Control=0x04000000, Alt=0x08000000, Meta=0x10000000
    if qt_modifiers & 0x02000000:
        metastate |= AMETA_SHIFT_ON
    if qt_modifiers & 0x04000000:
        metastate |= AMETA_CTRL_ON
    if qt_modifiers & 0x08000000:
        metastate |= AMETA_ALT_ON
    if qt_modifiers & 0x10000000:
        metastate |= AMETA_META_ON

    # Direct map lookup
    if qt_key in QT_TO_ANDROID_KEY_MAP:
        return QT_TO_ANDROID_KEY_MAP[qt_key], metastate

    # A-Z (Qt 0x41 - 0x5a)
    if 0x41 <= qt_key <= 0x5A:
        return KEYCODE_A + (qt_key - 0x41), metastate

    # 0-9 (Qt 0x30 - 0x39)
    if 0x30 <= qt_key <= 0x39:
        return KEYCODE_0 + (qt_key - 0x30), metastate

    return KEYCODE_UNKNOWN, metastate
