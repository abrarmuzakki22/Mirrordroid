# tests/test_phase3.py
# Unit and integration tests for Phase 3: Control & Input Injection.
# Tests mouse, touch gestures, multi-touch pinch simulation, keyboard translation,
# and bidirectional clipboard synchronization over real TCP sockets.

import os
import sys
import time
import unittest

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from client.control import (
    ACTION_DOWN,
    ACTION_MOVE,
    ACTION_UP,
    AMETA_CTRL_ON,
    AMETA_SHIFT_ON,
    KEYCODE_BACK,
    KEYCODE_ENTER,
    KEYCODE_DEL,
    KEYCODE_FORWARD_DEL,
    KEYCODE_TAB,
    KEYCODE_DPAD_UP,
    KEYCODE_DPAD_DOWN,
    KEYCODE_A,
    KEYCODE_Z,
    KEYCODE_0,
    KEYCODE_9,
    map_qt_key_to_android,
)
from client.control_manager import ControlManager
from client.mock import MockMirrorDroidServer

app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)


class TestKeycodeMapping(unittest.TestCase):
    """Tests Qt key to Android keycode mapping and metastate conversion."""

    def test_special_keys_mapping(self):
        # Enter / Return
        k, m = map_qt_key_to_android(0x01000004)
        self.assertEqual(k, KEYCODE_ENTER)

        # Backspace
        k, m = map_qt_key_to_android(0x01000003)
        self.assertEqual(k, KEYCODE_DEL)

        # Delete
        k, m = map_qt_key_to_android(0x01000007)
        self.assertEqual(k, KEYCODE_FORWARD_DEL)

        # Tab
        k, m = map_qt_key_to_android(0x01000001)
        self.assertEqual(k, KEYCODE_TAB)

        # Escape -> Back
        k, m = map_qt_key_to_android(0x01000000)
        self.assertEqual(k, KEYCODE_BACK)

        # Arrow Up
        k, m = map_qt_key_to_android(0x01000013)
        self.assertEqual(k, KEYCODE_DPAD_UP)

    def test_alphanumeric_mapping(self):
        # 'A'
        k, _ = map_qt_key_to_android(0x41)
        self.assertEqual(k, KEYCODE_A)

        # 'Z'
        k, _ = map_qt_key_to_android(0x5A)
        self.assertEqual(k, KEYCODE_Z)

        # '0'
        k, _ = map_qt_key_to_android(0x30)
        self.assertEqual(k, KEYCODE_0)

        # '9'
        k, _ = map_qt_key_to_android(0x39)
        self.assertEqual(k, KEYCODE_9)

    def test_metastate_conversion(self):
        # Shift modifier (Qt 0x02000000)
        _, m = map_qt_key_to_android(0x41, qt_modifiers=0x02000000)
        self.assertTrue(m & AMETA_SHIFT_ON)

        # Ctrl modifier (Qt 0x04000000)
        _, m = map_qt_key_to_android(0x41, qt_modifiers=0x04000000)
        self.assertTrue(m & AMETA_CTRL_ON)


class TestControlEndToEnd(unittest.TestCase):
    """Tests end-to-end control message injection with MockMirrorDroidServer."""

    @classmethod
    def setUpClass(cls):
        cls.server = MockMirrorDroidServer(
            host="127.0.0.1", video_port=27197, control_port=27198,
            width=720, height=1280
        )
        cls.server.start()
        time.sleep(0.1)

        cls.cm = ControlManager(host="127.0.0.1", port=27198)
        cls.cm.connect(timeout=3.0)
        
        # Wait until mock server accepts and registers the control client
        for _ in range(50):
            if cls.server._control_client is not None:
                break
            time.sleep(0.02)

    @classmethod
    def tearDownClass(cls):
        cls.cm.close()
        cls.server.stop()

    def setUp(self):
        self.server.received_events.clear()

    def test_single_touch_injection(self):
        # Press
        self.cm.handle_mouse_press(360, 640, 720, 1280, button=1, is_ctrl_pressed=False)
        time.sleep(0.05)
        # Move
        self.cm.handle_mouse_move(370, 650, 720, 1280, buttons=1)
        time.sleep(0.05)
        # Release
        self.cm.handle_mouse_release(370, 650, 720, 1280, button=1)
        time.sleep(0.05)

        events = self.server.received_events
        self.assertGreaterEqual(len(events), 3)

        # Event 1: touch DOWN
        t_down = events[0]
        self.assertEqual(t_down[0], 'touch')
        self.assertEqual(t_down[1], ACTION_DOWN)
        self.assertEqual(t_down[2], 0)  # pointer_id 0
        self.assertEqual(t_down[3], 360)
        self.assertEqual(t_down[4], 640)

        # Event 2: touch MOVE
        t_move = events[1]
        self.assertEqual(t_move[0], 'touch')
        self.assertEqual(t_move[1], ACTION_MOVE)
        self.assertEqual(t_move[3], 370)
        self.assertEqual(t_move[4], 650)

        # Event 3: touch UP
        t_up = events[2]
        self.assertEqual(t_up[0], 'touch')
        self.assertEqual(t_up[1], ACTION_UP)

    def test_right_click_back_and_middle_click_home(self):
        # Right click -> back_or_screen_on
        self.cm.handle_mouse_press(100, 100, 720, 1280, button=2, is_ctrl_pressed=False)
        time.sleep(0.05)
        self.assertEqual(self.server.received_events[-1][0], 'back_or_screen_on')

        # Middle click -> home keycode
        self.cm.handle_mouse_press(100, 100, 720, 1280, button=4, is_ctrl_pressed=False)
        time.sleep(0.05)
        last_evt = self.server.received_events[-1]
        self.assertEqual(last_evt[0], 'keycode')
        self.assertEqual(last_evt[2], 3)  # KEYCODE_HOME

    def test_scroll_injection(self):
        self.cm.handle_wheel(200, 300, 720, 1280, h_scroll=0.0, v_scroll=-1.5)
        time.sleep(0.05)
        last_evt = self.server.received_events[-1]
        self.assertEqual(last_evt[0], 'scroll')
        self.assertEqual(last_evt[1], 200)
        self.assertEqual(last_evt[2], 300)
        self.assertAlmostEqual(last_evt[4], -1.5, places=1)

    def test_pinch_to_zoom_dual_touch(self):
        # Ctrl + Mouse Press -> Dual touch pinch
        self.cm.handle_mouse_press(200, 400, 720, 1280, button=1, is_ctrl_pressed=True)
        time.sleep(0.05)

        events = [e for e in self.server.received_events if e[0] == 'touch']
        self.assertGreaterEqual(len(events), 2)

        # Pointer 0 at (200, 400)
        p0 = events[0]
        self.assertEqual(p0[2], 0)
        self.assertEqual(p0[3], 200)
        self.assertEqual(p0[4], 400)

        # Pointer 1 mirrored around center (360, 640):
        # Mirrored x = 2*360 - 200 = 520
        # Mirrored y = 2*640 - 400 = 880
        p1 = events[1]
        self.assertEqual(p1[2], 1)
        self.assertEqual(p1[3], 520)
        self.assertEqual(p1[4], 880)

        # Release dual touch
        self.cm.handle_mouse_release(200, 400, 720, 1280, button=1)
        time.sleep(0.05)

    def test_text_and_special_keys_injection(self):
        # Type unicode text "MirrorDroid 🚀"
        self.cm.handle_key_press(0, "MirrorDroid 🚀", modifiers=0)
        time.sleep(0.05)
        text_evt = [e for e in self.server.received_events if e[0] == 'text']
        self.assertTrue(len(text_evt) > 0)
        self.assertEqual(text_evt[-1][1], "MirrorDroid 🚀")

        # Press Enter key (0x01000004)
        self.cm.handle_key_press(0x01000004, "", modifiers=0)
        time.sleep(0.05)
        key_evt = [e for e in self.server.received_events if e[0] == 'keycode']
        self.assertTrue(len(key_evt) > 0)
        self.assertEqual(key_evt[-1][2], KEYCODE_ENTER)

    def test_bidirectional_clipboard_sync(self):
        # 1. Client -> Server: Paste action
        app.clipboard().setText("Test Paste from Desktop")
        self.cm.handle_key_press(0x56, "v", modifiers=0x04000000)  # Ctrl+V
        time.sleep(0.05)

        clip_evts = [e for e in self.server.received_events if e[0] == 'clipboard']
        self.assertTrue(len(clip_evts) > 0)
        self.assertTrue(clip_evts[-1][1])  # paste = True
        self.assertEqual(clip_evts[-1][2], "Test Paste from Desktop")

        # 2. Server -> Client: Device copied text notification
        received_text = []
        self.cm.clipboard_received_signal.connect(lambda t: received_text.append(t))

        self.server.send_clipboard("Copied from Android Phone")
        for _ in range(30):
            time.sleep(0.02)
            app.processEvents()
            if self.cm.get_desktop_clipboard() == "Copied from Android Phone":
                break

        self.assertTrue(len(received_text) > 0)
        self.assertEqual(received_text[0], "Copied from Android Phone")
        self.assertEqual(self.cm.get_desktop_clipboard(), "Copied from Android Phone")

    def test_device_rotation_notification(self):
        rotated_dims = []
        self.cm.device_rotated_signal.connect(lambda w, h: rotated_dims.append((w, h)))

        self.server.send_device_rotated(1080, 2400)
        for _ in range(20):
            time.sleep(0.02)
            app.processEvents()
            if rotated_dims:
                break

        self.assertTrue(len(rotated_dims) > 0)
        self.assertEqual(rotated_dims[0], (1080, 2400))


if __name__ == "__main__":
    unittest.main()
