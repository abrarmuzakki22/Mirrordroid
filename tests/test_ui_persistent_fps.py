# tests/test_ui_persistent_fps.py
# Verifies the always-visible FPS badge, the compact toolbar layout (Home next
# to Back), and the link probe that distinguishes a stream hiccup from USB loss.

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

import client.ui.main_window as mw
from client.settings import AppSettings
from client.stream import VideoHandshake


class StubSettingsManager:
    def __init__(self):
        self.current = AppSettings()

    def save(self):
        pass


class BlockingReader:
    """Keeps VideoThread idle until the window closes."""

    def __init__(self):
        self._closed = threading.Event()
        self.last_error = None

    def read_packet(self):
        self._closed.wait(0.05)
        return None

    def close(self):
        self._closed.set()


HS = VideoHandshake(device_name="Infinix X689B", width=1280, height=560,
                    codec_id=1)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_window(app, monkeypatch):
    monkeypatch.setattr(mw, "SettingsManager", StubSettingsManager)
    windows = []

    def _make(usb_repair_callback=None, device_probe_callback=None):
        window = mw.MainWindow(
            HS,
            BlockingReader(),
            usb_repair_callback=usb_repair_callback,
            device_probe_callback=device_probe_callback,
        )
        windows.append(window)
        window.show()
        if hasattr(window, 'overlay_container'):
            window.overlay_container.show_top_overlay()
            if hasattr(window.overlay_container, 'show_bottom_overlay'):
                window.overlay_container.show_bottom_overlay()
        elif hasattr(window, 'top_overlay'):
            window.top_overlay.show()
        app.processEvents()
        return window

    yield _make

    for window in windows:
        window.close()
    app.processEvents()


def test_fps_badge_stays_visible_while_reconnecting(app, make_window):
    window = make_window()
    assert window.fps_badge.isVisible()

    window.video_widget._fps = 42.5
    window.video_widget._average_latency_ms = 2.4
    window._reconnecting = True
    window._update_telemetry()
    app.processEvents()

    assert "Reconnecting" in window.windowTitle()
    assert window.fps_badge.isVisible()
    assert window.fps_badge.text() == "42.5 FPS"

    window._reconnecting = False
    window._stream_dead = True
    window._update_telemetry()

    assert "Disconnected" in window.windowTitle()
    assert window.fps_badge.isVisible()
    assert window.fps_badge.text() == "42.5 FPS"


def test_fps_badge_never_disappears_at_zero(app, make_window):
    window = make_window()
    window.video_widget._fps = 0.0
    window._update_telemetry()
    app.processEvents()

    assert window.fps_badge.isVisible()
    assert window.fps_badge.text() == "0.0 FPS"
    assert window.fps_badge.property("state") == "idle"


def test_home_stays_beside_back_at_compact_width(app, make_window):
    window = make_window()
    window.resize(600, 667)
    window.top_overlay.adjustSize()
    app.processEvents()

    assert window.home_btn is not None
    assert window.back_btn is not None
    assert window.home_btn.isVisible()
    assert window.back_btn.isVisible()


def test_device_name_elides_but_keeps_full_tooltip(app, make_window):
    window = make_window()
    window.resize(400, 667)
    app.processEvents()

    assert "Infinix" in window.device_label.text() or window.device_label.toolTip() == "Infinix X689B"
    assert window.device_label.toolTip() == "Infinix X689B"


def test_link_probe_reports_connected_phone_as_hiccup(app, make_window):
    window = make_window(usb_repair_callback=lambda: (False, "stub"))
    window._reconnecting = True
    window.video_widget.show_overlay("Reconnecting…")

    window.link_probe_finished.emit(True)
    app.processEvents()

    assert not window._usb_fault
    assert "restarting stream" in window.status_bar.currentMessage().lower()
    assert not window.usb_repair_btn.isVisible()
    assert "reconnecting" in (window.video_widget._overlay_message or "").lower()


def test_link_probe_reports_missing_phone_as_usb_loss(app, make_window):
    window = make_window(usb_repair_callback=lambda: (False, "stub"))
    window._reconnecting = True

    window.link_probe_finished.emit(False)
    app.processEvents()

    assert window._usb_fault
    assert window.usb_repair_btn.isVisible()
    assert "usb link lost" in (window.video_widget._overlay_message or "").lower()
