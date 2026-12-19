# tests/test_phase5.py
# Unit and integration tests for Phase 5: Polish, Settings, Shortcuts & Packaging.

import os
import sys
import unittest

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PySide6.QtCore import QByteArray
from PySide6.QtWidgets import QApplication

from client.settings import AppSettings, SettingsManager
from client.ui.help_dialog import HelpDialog, SHORTCUTS_DATA
from client.ui.settings_dialog import SettingsDialog

app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)


class TestSettingsPersistence(unittest.TestCase):
    """Tests AppSettings dataclass and SettingsManager persistence."""

    def setUp(self):
        self.manager = SettingsManager()
        self.manager.reset_to_defaults()

    def tearDown(self):
        self.manager.reset_to_defaults()

    def test_default_settings(self):
        s = self.manager.current
        self.assertEqual(s.bit_rate, 8_000_000)
        self.assertEqual(s.max_fps, 60)
        self.assertEqual(s.max_size, 0)
        self.assertFalse(s.stay_awake)
        self.assertFalse(s.turn_screen_off)
        self.assertTrue(s.audio_enabled)
        self.assertFalse(s.audio_dup)
        self.assertEqual(s.audio_codec, 1)
        self.assertEqual(s.audio_bit_rate, 128_000)
        self.assertEqual(s.audio_volume, 1.0)
        self.assertFalse(s.audio_muted)

    def test_save_and_load_settings(self):
        s = AppSettings(
            bit_rate=12_000_000,
            max_fps=90,
            max_size=1920,
            stay_awake=True,
            turn_screen_off=True,
            audio_enabled=False,
            audio_codec=2,
            audio_bit_rate=192_000,
            audio_volume=0.75,
            audio_muted=True,
            last_serial="emulator-5554",
            window_geometry=b"mock_qt_window_geometry_data",
        )
        self.manager.save(s)

        # Create a new manager instance to verify disk persistence via QSettings
        new_manager = SettingsManager()
        loaded = new_manager.load()

        self.assertEqual(loaded.bit_rate, 12_000_000)
        self.assertEqual(loaded.max_fps, 90)
        self.assertEqual(loaded.max_size, 1920)
        self.assertTrue(loaded.stay_awake)
        self.assertTrue(loaded.turn_screen_off)
        self.assertFalse(loaded.audio_enabled)
        self.assertEqual(loaded.audio_codec, 2)
        self.assertEqual(loaded.audio_bit_rate, 192_000)
        self.assertAlmostEqual(loaded.audio_volume, 0.75, places=2)
        self.assertTrue(loaded.audio_muted)
        self.assertEqual(loaded.last_serial, "emulator-5554")
        self.assertEqual(loaded.window_geometry, b"mock_qt_window_geometry_data")

    def test_to_bool_helper(self):
        self.assertTrue(SettingsManager._to_bool(True))
        self.assertTrue(SettingsManager._to_bool("true"))
        self.assertTrue(SettingsManager._to_bool("1"))
        self.assertTrue(SettingsManager._to_bool("yes"))
        self.assertTrue(SettingsManager._to_bool(1))

        self.assertFalse(SettingsManager._to_bool(False))
        self.assertFalse(SettingsManager._to_bool("false"))
        self.assertFalse(SettingsManager._to_bool("0"))
        self.assertFalse(SettingsManager._to_bool(0))
        self.assertFalse(SettingsManager._to_bool(None))


class TestSettingsDialog(unittest.TestCase):
    """Tests SettingsDialog UI elements, signal emission, and saving."""

    def setUp(self):
        self.manager = SettingsManager()
        self.manager.reset_to_defaults()

    def tearDown(self):
        self.manager.reset_to_defaults()

    def test_settings_dialog_instantiation_and_save(self):
        dlg = SettingsDialog(manager=self.manager)
        self.assertIsNotNone(dlg.bitrate_combo)
        self.assertIsNotNone(dlg.fps_combo)
        self.assertIsNotNone(dlg.size_combo)
        self.assertIsNotNone(dlg.audio_enable_cb)

        # Modify values in the UI controls
        idx_bitrate = dlg.bitrate_combo.findData(16_000_000)
        self.assertGreaterEqual(idx_bitrate, 0)
        dlg.bitrate_combo.setCurrentIndex(idx_bitrate)

        idx_fps = dlg.fps_combo.findData(120)
        self.assertGreaterEqual(idx_fps, 0)
        dlg.fps_combo.setCurrentIndex(idx_fps)

        dlg.stay_awake_cb.setChecked(True)
        dlg.audio_source_combo.setCurrentIndex(0)
        dlg.volume_slider.setValue(80)
        dlg.audio_mute_cb.setChecked(True)

        received_signal = []
        dlg.settings_saved.connect(lambda s: received_signal.append(s))

        # Trigger save
        dlg._on_save()

        self.assertEqual(len(received_signal), 1)
        saved = received_signal[0]
        self.assertEqual(saved.bit_rate, 16_000_000)
        self.assertEqual(saved.max_fps, 120)
        self.assertTrue(saved.stay_awake)
        self.assertEqual(saved.audio_source, 0)
        self.assertAlmostEqual(saved.audio_volume, 0.8, places=2)
        self.assertTrue(saved.audio_muted)

        # Check persistence
        loaded = self.manager.load()
        self.assertEqual(loaded.bit_rate, 16_000_000)
        self.assertEqual(loaded.max_fps, 120)
        self.assertTrue(loaded.stay_awake)
        self.assertEqual(loaded.audio_source, 0)
        self.assertAlmostEqual(loaded.audio_volume, 0.8, places=2)
        self.assertTrue(loaded.audio_muted)


class TestHelpDialog(unittest.TestCase):
    """Tests HelpDialog shortcuts content and structure."""

    def test_help_dialog_content(self):
        dlg = HelpDialog()
        self.assertIsNotNone(dlg)
        self.assertGreaterEqual(len(SHORTCUTS_DATA), 10)

        # Verify key shortcuts exist in data
        keys = [item[1] for item in SHORTCUTS_DATA]
        self.assertTrue(any("F11" in k for k in keys))
        self.assertTrue(any("F12" in k for k in keys))
        self.assertTrue(any("F9" in k for k in keys))
        self.assertTrue(any("F8" in k for k in keys))
        self.assertTrue(any("F1" in k for k in keys))
        self.assertTrue(any("Esc" in k for k in keys))


class TestPackagingSanity(unittest.TestCase):
    """Tests packaging spec and build script configuration."""

    def test_spec_file_exists_and_valid_syntax(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        spec_path = os.path.join(project_root, "mirrordroid.spec")
        self.assertTrue(os.path.exists(spec_path))

        with open(spec_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("mirrordroid_view.py", content)
        self.assertIn("hidden_imports", content)
        self.assertIn("PySide6", content)
        self.assertIn("av", content)

    def test_build_script_exists(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        script_path = os.path.join(project_root, "scripts", "build_executable.py")
        self.assertTrue(os.path.exists(script_path))

    def test_low_bitrate_and_fps_persist_on_save_and_load(self):
        mgr = SettingsManager()
        mgr.reset_to_defaults()
        dlg = SettingsDialog(manager=mgr)
        idx_4m = dlg.bitrate_combo.findData(4_000_000)
        idx_30 = dlg.fps_combo.findData(30)
        idx_720 = dlg.size_combo.findData(1280)
        self.assertGreaterEqual(idx_4m, 0)
        self.assertGreaterEqual(idx_30, 0)
        self.assertGreaterEqual(idx_720, 0)
        dlg.bitrate_combo.setCurrentIndex(idx_4m)
        dlg.fps_combo.setCurrentIndex(idx_30)
        dlg.size_combo.setCurrentIndex(idx_720)
        dlg._on_save()

        reloaded = SettingsManager().load()
        self.assertEqual(reloaded.bit_rate, 4_000_000)
        self.assertEqual(reloaded.max_fps, 30)
        self.assertEqual(reloaded.max_size, 1280)
        mgr.reset_to_defaults()

    def test_updater_version_comparison(self):
        from client.updater import is_newer_version
        self.assertTrue(is_newer_version("v1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("1.2.0", "1.0.9"))
        self.assertFalse(is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))

    def test_updater_progress_dialog_and_cancel(self):
        from unittest.mock import patch
        from client.ui.unified_shell import UnifiedWorkspaceWindow
        from client.adb import AdbManager

        win = UnifiedWorkspaceWindow(adb_manager=AdbManager(), background_mode=True)
        try:
            win._show_update_progress_dialog("1.2.0")
            win._on_update_progress(5 * 1024 * 1024, 10 * 1024 * 1024, "Mengunduh pembaruan...")
            self.assertEqual(win._update_progress_dlg._bar.value(), 50)
            self.assertIn("5.0 MB / 10.0 MB (50%)", win._update_progress_dlg._lbl_detail.text())
            self.assertEqual(win.btn_check_update.text(), "⟳ 50%")
            with patch("PySide6.QtWidgets.QMessageBox.information"):
                win._on_update_downloaded(False, "", cancelled=True)
            self.assertIsNone(win._update_progress_dlg)
        finally:
            win.remote_panel.shutdown_service()
            win.close()


if __name__ == "__main__":
    unittest.main()
