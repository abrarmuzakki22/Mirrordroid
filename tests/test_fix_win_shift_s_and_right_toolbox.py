import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import QApplication, QFrame, QSlider
from PySide6.QtGui import QKeyEvent, QFocusEvent

import client.control_manager as cm
from client.ui.video_widget import VideoWidget
import client.ui.main_window as mw


def test_windows_key_detection():
    # Calling without error
    assert isinstance(cm.is_windows_key_physically_down(), bool)


def test_video_widget_system_key_filter():
    app = QApplication.instance() or QApplication([])
    widget = VideoWidget()
    widget.set_device_dimensions(1080, 2400)
    widget.load_keymap_profile("roblox")
    widget.set_game_mode(True)

    # Simulate fake control manager sender
    class DummySender:
        def __init__(self):
            self.touches = []
        def inject_touch(self, action, pointer_id, x, y, w, h, pressure=0, buttons=0):
            self.touches.append((action, pointer_id, x, y))

    class DummyCM:
        def __init__(self):
            self.sender = DummySender()
            self.handled_keys = []
        def handle_key_press(self, k, t, m):
            self.handled_keys.append((k, t, m))

    dcm = DummyCM()
    widget.control_manager = dcm

    # Press Shift normally (without Win key) -> action key injected
    shift_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
    widget.keyPressEvent(shift_event)
    assert Qt.Key.Key_Shift in widget._pressed_action_keys

    # Now simulate focus out (e.g. Snipping tool opened)
    focus_out_event = QFocusEvent(QEvent.Type.FocusOut)
    widget.focusOutEvent(focus_out_event)

    # Verify all touches and keys were released
    assert len(widget._pressed_action_keys) == 0
    assert len(widget._active_action_pointers) == 0
    # Last touch injected should be ACTION_UP (1)
    assert len(dcm.sender.touches) >= 2
    assert dcm.sender.touches[-1][0] == 1  # ACTION_UP

    # Press with MetaModifier (Windows key) -> ignored
    win_shift_s = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.ShiftModifier)
    widget.keyPressEvent(win_shift_s)
    # Should not add 'S' to WASD or forward to control manager
    assert Qt.Key.Key_S not in widget._pressed_wasd
    assert len(dcm.handled_keys) == 0


def test_right_floating_toolbox_layout():
    app = QApplication.instance() or QApplication([])
    container = mw.WorkspaceOverlayContainer()
    vw = VideoWidget()
    top_overlay = QFrame()
    top_overlay.setMinimumHeight(84)
    left_tb = QFrame()
    left_tb.setMinimumHeight(220)
    left_tb.setMinimumWidth(44)
    right_tb = QFrame()
    right_tb.setMinimumHeight(260)
    right_tb.setMinimumWidth(44)

    container.set_widgets(vw, top_overlay, left_tb, right_floating_toolbox=right_tb)
    container.resize(1200, 800)
    container.show()
    container.update_overlay_geometry()

    # Check right toolbox geometry is anchored on right edge
    assert not right_tb.isHidden()
    assert right_tb.x() > 1100  # right side
    assert right_tb.y() >= 0
