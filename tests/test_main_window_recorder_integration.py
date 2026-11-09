# tests/test_main_window_recorder_integration.py
# Verification of MainWindow screen & audio recording lifecycle.

import os
import time
import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QApplication
from client.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])

@pytest.fixture
def mock_main_window(tmp_path):
    handshake = MagicMock()
    handshake.device_name = "TestPhone"
    handshake.width = 720
    handshake.height = 1280
    handshake.max_fps = 30
    handshake.codec_id = 0x68323634

    audio_handshake = MagicMock()
    audio_handshake.sample_rate = 48000
    audio_handshake.channels = 2

    reader = MagicMock()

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
        ap_instance.is_muted.return_value = False
        ap_instance.get_volume.return_value = 1.0
        mock_ap.return_value = ap_instance

        vt_instance = MagicMock()
        mock_vt.return_value = vt_instance

        win = MainWindow(
            handshake=handshake,
            reader=reader,
            controller=None,
            audio_reader=MagicMock(),
            audio_handshake=audio_handshake
        )
        yield win
        win.close()


def test_main_window_recording_toggle_and_piping(mock_main_window, tmp_path):
    win = mock_main_window
    assert win._recording is False
    assert win._recorder is None

    # Start recording
    with patch("client.recorder.get_default_record_dir", return_value=str(tmp_path)):
        win._toggle_recording()

    assert win._recording is True
    assert win._recorder is not None
    assert win._recorder._running is True
    assert "background-color" in win.record_btn.styleSheet()

    # Feed a video frame
    frame_mock = MagicMock()
    frame_mock.data = b"\x00\xFF\x00" * (720 * 1280)
    frame_mock.width = 720
    frame_mock.height = 1280
    frame_mock.linesize = 720 * 3
    frame_mock.receive_time = time.perf_counter()

    with patch.object(win.video_thread.pipeline, "get_nowait", side_effect=[frame_mock, None]):
        win._on_video_frame()

    # Feed an audio chunk
    pcm_chunk = b"\x00\x00" * 960 * 2
    win._on_audio_pcm_chunk(pcm_chunk)

    # Stop recording
    win._toggle_recording()
    assert win._recording is False
    assert win._recorder is None
    assert win.record_btn.styleSheet() == ""
