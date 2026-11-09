# tests/test_device_switching_dual_screen.py
# Verification of device switching and dual-screen (multi-device) mirroring.

import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QApplication
from client.adb import AdbDevice, DeviceState
from client.session import allocate_device_ports, register_window, unregister_window, ACTIVE_WINDOWS
from client.ui.device_picker import DevicePicker
from client.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])


def test_allocate_device_ports_no_collision():
    """Different devices must be allocated disjoint, collision-free local ports."""
    mock_adb = MagicMock()
    mock_adb._run_adb.return_value.stdout = "serial1 tcp:27183 localabstract:mirrordroid_video\nserial1 tcp:27184 localabstract:mirrordroid_control\n"

    # Allocating ports for serial2 must NOT use 27183 or 27184
    v2, c2, a2 = allocate_device_ports("serial2", mock_adb)
    assert v2 != 27183
    assert c2 != 27184
    assert v2 >= 27193


def test_device_picker_switching_and_dual_screen_options():
    """DevicePicker must offer device switching and dual-screen buttons."""
    mock_adb = MagicMock()
    dev1 = AdbDevice(serial="PHONE_1", state=DeviceState.DEVICE, model="PhoneOne")
    dev2 = AdbDevice(serial="PHONE_2", state=DeviceState.DEVICE, model="PhoneTwo")
    mock_adb.list_devices.return_value = [dev1, dev2]

    picker = DevicePicker(mock_adb, current_serial="PHONE_1")

    # Current device must be recognized and labeled
    assert picker.current_serial == "PHONE_1"
    assert len(picker.all_ready_devices) == 2
    assert not picker.dual_all_btn.isHidden()

    # Selecting PHONE_2 should enable dual screen button and show "Beralih"
    picker._update_selected_device(dev2)
    assert picker.dual_screen_btn.isEnabled() is True
    assert "Beralih" in picker.connect_btn.text()

    # Triggering dual screen button
    picker._on_dual_screen_clicked()
    assert picker.is_dual_screen_requested is True


def test_main_window_switch_device_pipeline():
    """MainWindow._switch_device gracefully updates device connection to new target."""
    handshake1 = MagicMock()
    handshake1.device_name = "PhoneOne"
    handshake1.width = 720
    handshake1.height = 1280
    handshake1.codec_id = 0x68323634

    reader1 = MagicMock()
    mock_adb = MagicMock()

    with patch("client.ui.main_window.SettingsManager") as mock_sm, \
         patch("client.ui.main_window.H264Decoder") as mock_dec, \
         patch("client.ui.main_window.VideoThread") as mock_vt, \
         patch("client.audio.AudioPlayer") as mock_ap, \
         patch("client.audio.AudioThread") as mock_at:
        sm_instance = MagicMock()
        mock_sm.return_value = sm_instance
        sm_instance.current.window_geometry = None
        sm_instance.current.always_on_top = False

        ap_instance = MagicMock()
        ap_instance.error_message = None
        mock_ap.return_value = ap_instance

        win = MainWindow(
            handshake=handshake1,
            reader=reader1,
            serial="PHONE_1",
            adb=mock_adb
        )

        assert win.serial == "PHONE_1"

        # Mock successful session for PHONE_2
        mock_res = MagicMock()
        mock_res.serial = "PHONE_2"
        mock_res.device_name = "PhoneTwo"
        mock_res.handshake.width = 1080
        mock_res.handshake.height = 2400
        mock_res.reader = MagicMock()
        mock_res.controller = MagicMock()
        mock_res.audio_reader = None
        mock_res.audio_handshake = None

        win._on_switch_device_success(mock_res)

        assert win.serial == "PHONE_2"
        assert "PhoneTwo" in win.windowTitle()
        assert win.video_widget._device_width == 1080
        assert win.video_widget._device_height == 2400

        win.close()


def test_multi_window_close_does_not_kill_other_window():
    """Closing one window when dual screen is active does not quit the application."""
    mock_win1 = MagicMock()
    mock_win1.isVisible.return_value = True
    mock_win2 = MagicMock()
    mock_win2.isVisible.return_value = True

    ACTIVE_WINDOWS.clear()
    register_window(mock_win1)
    register_window(mock_win2)

    assert len(ACTIVE_WINDOWS) == 2

    unregister_window(mock_win1)
    remaining = [w for w in ACTIVE_WINDOWS if w is not mock_win1 and w.isVisible()]
    assert len(remaining) == 1
    assert remaining[0] is mock_win2

    ACTIVE_WINDOWS.clear()


def test_adb_server_processes_isolation():
    """AdbManager must track server processes by serial so killing one does not stop the other."""
    from client.adb import AdbManager
    adb = AdbManager()
    adb._run_adb = MagicMock()
    proc1 = MagicMock()
    proc2 = MagicMock()

    adb._server_processes["DEVICE_1"] = proc1
    adb._server_processes["DEVICE_2"] = proc2

    # Killing DEVICE_1 should only terminate proc1
    adb.kill_server("DEVICE_1")
    proc1.terminate.assert_called_once()
    proc2.terminate.assert_not_called()
    assert "DEVICE_1" not in adb._server_processes
    assert adb._server_processes["DEVICE_2"] is proc2


def test_audio_sink_stall_recovery():
    """AudioPlayer write_pcm automatically recovers if QAudioSink stalls."""
    from client.audio import AudioPlayer
    handshake = MagicMock()
    handshake.sample_rate = 48000
    handshake.channels = 2

    with patch("client.audio.QAudioSink") as mock_sink_cls, \
         patch("client.audio.QMediaDevices") as mock_devices:
        player = AudioPlayer(handshake)
        player._io_device = MagicMock()
        player._io_device.write.return_value = 0  # Simulate stalled sink
        player._sink = MagicMock()
        player._sink.state.return_value.name = "StoppedState"
        player._sink.error.return_value.value = 1

        with patch.object(player, "_init_audio_sink") as mock_init:
            dummy_pcm = b"\x00" * 400
            for _ in range(35):
                player.write_pcm(dummy_pcm)
            mock_init.assert_called()

