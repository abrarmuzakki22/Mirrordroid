# tests/test_wifi_lan.py
# Tests for Wi-Fi / LAN connection features, device picker wireless actions,
# and settings persistence.

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PySide6.QtWidgets import QApplication

from client.adb import AdbDevice, AdbManager, DeviceState
from client.settings import AppSettings, SettingsManager
from client.ui.device_picker import DevicePicker

app = QApplication.instance() or QApplication(sys.argv)


class TestWifiSettings(unittest.TestCase):
    def setUp(self):
        self.mgr = SettingsManager()
        self.mgr.reset_to_defaults()

    def tearDown(self):
        self.mgr.reset_to_defaults()

    def test_last_wifi_ip_persistence(self):
        s = self.mgr.current
        self.assertEqual(s.last_wifi_ip, "")

        s.last_wifi_ip = "192.168.1.105:5555"
        self.mgr.save(s)

        loaded = SettingsManager().load()
        self.assertEqual(loaded.last_wifi_ip, "192.168.1.105:5555")


class TestDevicePickerWifi(unittest.TestCase):
    def setUp(self):
        self.adb = MagicMock(spec=AdbManager)
        self.mgr = SettingsManager()
        self.mgr.reset_to_defaults()
        self.mgr.current.last_wifi_ip = "192.168.1.50:5555"
        self.mgr.save()

    def test_device_picker_prefills_wifi_ip(self):
        picker = DevicePicker(self.adb)
        self.assertEqual(picker.ip_input.text(), "192.168.1.50:5555")

    def test_switch_wifi_button_enabled_only_for_usb(self):
        usb_dev = AdbDevice(serial="069902619H000984", state=DeviceState.DEVICE, model="Infinix X689B")
        wifi_dev = AdbDevice(serial="192.168.1.15:5555", state=DeviceState.DEVICE, model="Infinix X689B", is_wifi=True)

        self.adb.list_devices.return_value = [usb_dev, wifi_dev]
        picker = DevicePicker(self.adb)

        # Select USB device -> Switch to Wi-Fi button enabled
        picker.list_widget.setCurrentRow(0)
        self.assertTrue(picker.switch_wifi_btn.isEnabled())

        # Select Wi-Fi device -> Switch to Wi-Fi button disabled (already Wi-Fi)
        picker.list_widget.setCurrentRow(1)
        self.assertFalse(picker.switch_wifi_btn.isEnabled())

    def test_scan_lan_devices_mock(self):
        with patch.object(self.adb, "scan_lan_devices", return_value=["192.168.1.100:5555"]), \
             patch("PySide6.QtWidgets.QMessageBox.information"):
            picker = DevicePicker(self.adb)
            picker._on_scan_lan_done(True, ["192.168.1.100:5555"], "")
            self.assertEqual(picker.ip_input.text(), "192.168.1.100:5555")
            self.assertEqual(self.mgr.load().last_wifi_ip, "192.168.1.100:5555")

    def test_wifi_connect_done_updates_settings(self):
        with patch("PySide6.QtWidgets.QMessageBox.information"), \
             patch("PySide6.QtWidgets.QMessageBox.critical"):
            picker = DevicePicker(self.adb)
            picker._on_wifi_connect_done(True, "192.168.1.200:5555", "")
            self.assertEqual(self.mgr.load().last_wifi_ip, "192.168.1.200:5555")
        picker._on_wifi_connect_done(True, "192.168.1.200:5555", "")
        self.assertEqual(self.mgr.load().last_wifi_ip, "192.168.1.200:5555")


class TestPortForwardResilience(unittest.TestCase):
    def setUp(self):
        self.adb = AdbManager()

    def test_forward_fallback_to_dynamic_port_on_10048(self):
        from subprocess import CompletedProcess
        from client.adb import AdbError

        def mock_run_adb(args, **kwargs):
            if args[2:] == ["forward", "tcp:27183", "localabstract:mirrordroid_video"]:
                raise AdbError("adb.exe: error: cannot bind listener: cannot bind to 127.0.0.1:27183: Only one usage of each socket address (protocol/network address/port) is normally permitted. (10048)")
            elif args[2:] == ["forward", "tcp:0", "localabstract:mirrordroid_video"]:
                return CompletedProcess(args=args, returncode=0, stdout="54321\n", stderr="")
            elif "forward" in args and "--list" in args:
                return CompletedProcess(args=args, returncode=0, stdout="", stderr="")
            return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

        with patch.object(self.adb, "_run_adb", side_effect=mock_run_adb):
            port = self.adb.forward("test_serial", 27183, "mirrordroid_video")
            self.assertEqual(port, 54321)

    def test_forward_already_present_reuses_port(self):
        from subprocess import CompletedProcess

        def mock_run_adb(args, **kwargs):
            if "forward" in args and "--list" in args:
                return CompletedProcess(
                    args=args, returncode=0,
                    stdout="test_serial tcp:27183 localabstract:mirrordroid_video\n",
                    stderr=""
                )
            raise AssertionError("Should not run other ADB commands when already forwarded")

        with patch.object(self.adb, "_run_adb", side_effect=mock_run_adb):
            port = self.adb.forward("test_serial", 27183, "mirrordroid_video")
            self.assertEqual(port, 27183)


if __name__ == "__main__":
    unittest.main()
