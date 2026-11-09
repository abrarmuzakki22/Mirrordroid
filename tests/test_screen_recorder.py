import os
import tempfile
import time
import numpy as np
import pytest

from client.recorder import ScreenRecorder, get_default_record_dir


def test_default_record_dir():
    d = get_default_record_dir()
    assert os.path.exists(d)
    assert "MirrorDroid" in d


def test_screen_recorder_lifecycle():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_file = os.path.join(tmpdir, "test_rec.mp4")
        w, h = 320, 240
        recorder = ScreenRecorder(width=w, height=h, fps=30, output_path=out_file, include_audio=True)
        recorder.start()

        # Write 15 mock video frames
        for _ in range(15):
            rgb = np.full((h, w, 3), 128, dtype=np.uint8).tobytes()
            recorder.write_video_frame(rgb, w, h)
            # Write mock S16LE audio chunk (48000Hz stereo: 1920 bytes = 20ms)
            audio = np.zeros(960, dtype=np.int16).tobytes()
            recorder.write_audio_pcm(audio)
            time.sleep(0.01)

        saved_path = recorder.stop()
        assert saved_path == out_file
        assert os.path.isfile(out_file)
        assert os.path.getsize(out_file) > 1000
        assert recorder.frames_recorded == 15
        assert recorder.duration > 0.0

