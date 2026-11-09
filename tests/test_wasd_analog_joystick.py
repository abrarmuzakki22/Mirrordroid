# tests/test_wasd_analog_joystick.py
# Unit tests verifying emulator-grade continuous analog drag for WASD game controls.

import pytest
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QKeyEvent

from client.ui.video_widget import VideoWidget

# Ensure a QApplication exists for widget testing
app = QApplication.instance() or QApplication(sys.argv)


class MockControlManager:
    def __init__(self):
        self.events = []
        self.sender = self

    def handle_joystick_touch(self, action: int, x: int, y: int, screen_w: int, screen_h: int):
        self.events.append({
            "action": action,
            "x": x,
            "y": y,
            "screen_w": screen_w,
            "screen_h": screen_h
        })

    def inject_touch(self, action, pointer_id, x, y, screen_w, screen_h, pressure=0, buttons=0):
        self.events.append({
            "action": action,
            "pointer_id": pointer_id,
            "x": x,
            "y": y,
            "screen_w": screen_w,
            "screen_h": screen_h,
            "pressure": pressure,
            "buttons": buttons
        })


@pytest.fixture
def video_widget():
    widget = VideoWidget()
    widget.set_device_dimensions(1080, 1920)
    widget.control_manager = MockControlManager()
    widget.set_game_mode(True)
    yield widget
    widget.set_game_mode(False)
    widget.deleteLater()


def test_wasd_initial_press_emits_down_and_drag_progression(video_widget):
    """
    Pressing W must NOT perform an instant click/tap.
    It must inject ACTION_DOWN at the center followed by drag progression frames,
    and start the high-frequency keep-alive motion timer.
    """
    cm = video_widget.control_manager
    cm.events.clear()

    # Simulate pressing 'W'
    press_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_w)

    assert video_widget._joystick_active is True
    assert video_widget._wasd_timer.isActive() is True
    assert Qt.Key.Key_W in video_widget._pressed_wasd

    # Check event sequence
    assert len(cm.events) >= 3

    # First event: ACTION_DOWN (0) at center
    first_evt = cm.events[0]
    dev_cx = int(video_widget.joystick_pos[0] * 1080)
    dev_cy = int(video_widget.joystick_pos[1] * 1920)
    assert first_evt["action"] == 0
    assert first_evt["x"] == dev_cx
    assert first_evt["y"] == dev_cy

    # Subsequent events: ACTION_MOVE (2) dragging progressively outward
    move_events = [e for e in cm.events if e["action"] == 2]
    assert len(move_events) >= 2
    # Moving up means Y decreases
    for me in move_events:
        assert me["y"] < dev_cy


def test_wasd_timer_tick_streams_continuous_drag_events(video_widget):
    """
    While holding WASD, the timer pulses continuous ACTION_MOVE events
    with rock-solid coordinates (zero jitter/dithering) so characters move smoothly without shaking.
    """
    cm = video_widget.control_manager
    press_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_w)

    cm.events.clear()

    # Trigger 5 timer ticks (simulating 125ms of holding 'W')
    for _ in range(5):
        video_widget._on_wasd_timer_tick()

    assert len(cm.events) == 5
    for evt in cm.events:
        assert evt["action"] == 2  # Continuous ACTION_MOVE drag

    # Once settled, coordinates must be completely stable without shaking/alternating
    assert cm.events[-1]["x"] == cm.events[-2]["x"]
    assert cm.events[-1]["y"] == cm.events[-2]["y"]

    # Verify visual stick deflection is active (pointing up)
    assert video_widget._current_stick_vec[1] < 0.0


def test_wasd_directional_transition_smoothness(video_widget):
    """
    Transitioning from W to W+D (diagonal) updates target vector smoothly
    without lifting the touch or emitting ACTION_UP.
    """
    cm = video_widget.control_manager
    press_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_w)

    cm.events.clear()

    # Now press 'D' while 'W' is still held
    press_d = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_d)

    assert Qt.Key.Key_W in video_widget._pressed_wasd
    assert Qt.Key.Key_D in video_widget._pressed_wasd

    # No ACTION_UP should have been fired
    up_events = [e for e in cm.events if e["action"] == 1]
    assert len(up_events) == 0

    # Target vector is normalized diagonal
    assert video_widget._target_stick_vec[0] > 0.6  # Positive X (Right)
    assert video_widget._target_stick_vec[1] < -0.6 # Negative Y (Up)


def test_wasd_release_emits_action_up_and_stops_timer(video_widget):
    """
    Releasing all WASD keys stops the motion timer, emits ACTION_UP,
    and returns the joystick to center.
    """
    cm = video_widget.control_manager
    press_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_w)

    assert video_widget._wasd_timer.isActive() is True
    cm.events.clear()

    # Release 'W'
    rel_w = QKeyEvent(QKeyEvent.Type.KeyRelease, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyReleaseEvent(rel_w)

    assert video_widget._joystick_active is False
    assert video_widget._wasd_timer.isActive() is False
    assert video_widget._current_stick_vec == [0.0, 0.0]

    # Verify ACTION_UP (1) was emitted
    up_events = [e for e in cm.events if e["action"] == 1]
    assert len(up_events) == 1


def test_wasd_cleanup_on_game_mode_disable(video_widget):
    """
    Disabling game mode or triggering emergency release stops timer and cleans up pointer.
    """
    cm = video_widget.control_manager
    press_w = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier)
    video_widget.keyPressEvent(press_w)

    assert video_widget._joystick_active is True
    assert video_widget._wasd_timer.isActive() is True

    # Disable game mode
    video_widget.set_game_mode(False)

    assert video_widget._joystick_active is False
    assert video_widget._wasd_timer.isActive() is False
    assert len(video_widget._pressed_wasd) == 0
