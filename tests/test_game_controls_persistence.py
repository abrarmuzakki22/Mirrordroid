# tests/test_game_controls_persistence.py
import os
import sys
import json
import pytest

# Add project root to sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QMouseEvent

# Ensure a QApplication exists for widget testing
app = QApplication.instance() or QApplication(sys.argv)

from client.settings import SettingsManager, AppSettings, DEFAULT_KEYMAPS
from client.ui.video_widget import VideoWidget


def test_settings_manager_keymap_persistence(tmp_path):
    sm = SettingsManager()
    
    # Verify default profiles exist
    assert "roblox" in DEFAULT_KEYMAPS
    assert "rpg" in DEFAULT_KEYMAPS
    
    # Verify RPG default buttons include 1, 2, 3
    rpg_default = DEFAULT_KEYMAPS["rpg"]
    button_keys = [b["key"] for b in rpg_default["buttons"]]
    assert "1" in button_keys
    assert "2" in button_keys
    assert "3" in button_keys

    # Save a custom keymap for RPG
    custom_rpg = {
        "name": "Custom RPG Test",
        "wasd": {"x": 0.25, "y": 0.75, "radius": 0.15},
        "buttons": [
            {"id": "btn_1", "key": "1", "name": "1", "x": 0.30, "y": 0.85, "radius": 20},
            {"id": "btn_f", "key": "F", "name": "F", "x": 0.70, "y": 0.55, "radius": 22},
        ]
    }
    sm.save_keymap("rpg", custom_rpg)
    
    # Active profile should be updated to rpg
    assert sm.current.joystick_profile == "rpg"
    assert sm.current.joystick_x == 0.25
    assert sm.current.joystick_y == 0.75
    
    # Reload from settings manager
    loaded_keymap = sm.get_keymap("rpg")
    assert loaded_keymap["name"] == "Custom RPG Test"
    assert len(loaded_keymap["buttons"]) == 2
    assert loaded_keymap["wasd"]["x"] == 0.25


def test_video_widget_auto_saves_on_edit_mode_operations():
    sm = SettingsManager()
    vw = VideoWidget()
    vw.settings_manager = sm
    vw.resize(800, 600)
    vw.set_device_dimensions(1080, 2400)
    
    # Load RPG profile
    vw.load_keymap_profile("rpg", sm)
    assert vw.joystick_profile == "rpg"
    
    # Enable edit mode
    vw.toggle_keymapper_edit_mode(True)
    assert vw.keymapper_edit_mode is True
    assert vw.game_mode_enabled is True
    
    # Add a custom button
    vw.active_buttons.append({
        "id": "btn_test",
        "key": "Z",
        "name": "Z",
        "x": 0.5,
        "y": 0.5,
        "radius": 22
    })
    vw._update_button_map()
    vw.save_current_keymap()
    
    # Check that settings manager and custom_keymaps_json updated
    saved_keymap = sm.get_keymap("rpg")
    keys_in_saved = [b["key"] for b in saved_keymap["buttons"]]
    assert "Z" in keys_in_saved
    
    # Drag WASD and release
    vw._dragged_node = "wasd"
    vw.joystick_pos = [0.22, 0.68]
    # Simulate mouse release
    release_event = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPointF(100, 100),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier
    )
    vw.mouseReleaseEvent(release_event)
    assert vw._dragged_node is None
    
    # Check that new WASD position was auto-saved
    updated_keymap = sm.get_keymap("rpg")
    assert updated_keymap["wasd"]["x"] == 0.22
    assert updated_keymap["wasd"]["y"] == 0.68
    
    # Toggle off edit mode -> should auto-save
    vw.toggle_keymapper_edit_mode(False)
    assert vw.keymapper_edit_mode is False


def test_close_and_reopen_restores_custom_configuration():
    sm = SettingsManager()
    vw = VideoWidget()
    vw.settings_manager = sm
    vw.load_keymap_profile("rpg", sm)
    
    # Modify joystick opacity, scale, and add a special button
    vw.joystick_opacity = 0.85
    vw.button_radius_scale = 1.25
    vw.active_buttons = [
        {"id": "btn_special", "key": "Tab", "name": "Tab", "x": 0.10, "y": 0.20, "radius": 25}
    ]
    vw.joystick_pos = [0.33, 0.66]
    vw.save_current_keymap()
    
    # Simulate MainWindow closeEvent logic
    sm.current.joystick_profile = vw.joystick_profile
    sm.current.joystick_x = vw.joystick_pos[0]
    sm.current.joystick_y = vw.joystick_pos[1]
    sm.current.joystick_opacity = vw.joystick_opacity
    sm.current.button_radius_scale = vw.button_radius_scale
    sm.current.game_mode = True
    sm.save()
    
    # Now simulate a brand new instance opening
    new_sm = SettingsManager()
    new_vw = VideoWidget()
    new_vw.settings_manager = new_sm
    
    s = new_sm.current
    assert s.joystick_profile == "rpg"
    assert s.game_mode is True
    assert abs(s.joystick_opacity - 0.85) < 0.01
    assert abs(s.button_radius_scale - 1.25) < 0.01
    
    # Load profile in new VideoWidget
    new_vw.joystick_opacity = s.joystick_opacity
    new_vw.button_radius_scale = s.button_radius_scale
    new_vw.load_keymap_profile(s.joystick_profile, new_sm)
    
    # Verify exact custom buttons and position were restored!
    assert len(new_vw.active_buttons) == 1
    assert new_vw.active_buttons[0]["key"] == "Tab"
    assert new_vw.joystick_pos[0] == 0.33
    assert new_vw.joystick_pos[1] == 0.66

